# -----------------------------------------------------------------------------
# tests/backend/integration/test_click_to_conversion.py
#
# Who gets paid for a sale: ineligible clicks reject it, one order and one click
# each earn once (also under concurrency and across partners), first/last-click
# choose among the customer's own clicks, and a code sale never takes a click.
# -----------------------------------------------------------------------------

import asyncio
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from app.models.commission import Commission
from app.models.referral import ReferralCode, ReferralConversion
from app.schemas.referral_conversion import ConversionCreate
from app.services.referral_conversion_service import ReferralConversionService
from tests.backend.integration.test_business_rules import API, _add_click, _now, _set_setting, _wallet


async def _sell(client, seed, ref, value="100.00", **evidence):
    return await client.post(
        f"{API}/referrals/conversions",
        json={"external_reference": ref, "conversion_value": value, **evidence},
        headers=seed["admin_headers"],
    )


async def _balance(session_factory, partner_id) -> Decimal:
    return (await _wallet(session_factory, partner_id)).balance


async def _count(session_factory, model) -> int:
    async with session_factory() as s:
        return (await s.execute(select(func.count()).select_from(model))).scalar_one()


@pytest_asyncio.fixture
async def other(session_factory, seed, partner_factory) -> dict:
    """A second active partner with code OTHER123."""
    async with session_factory() as s:
        partner = await partner_factory(s, email="other@x.io", tier_id=seed["bronze_tier_id"])
        s.add(ReferralCode(id=uuid.uuid4(), partner_id=partner["partner_id"], code="OTHER123", is_active=True))
        await s.commit()
    return partner


@pytest.mark.parametrize("kind,reason", [
    ("expired", "outside_window"), ("synthetic", "unknown_click"), ("fabricated", "unknown_click"),
])
async def test_ineligible_click_is_rejected_and_nothing_is_paid(client, seed, session_factory, kind, reason) -> None:
    when = _now() - timedelta(days=60 if kind == "expired" else 0)
    click = uuid.uuid4() if kind == "fabricated" else await _add_click(
        session_factory, seed["partner_id"], seed["link_id"], when, synthetic=kind == "synthetic"
    )
    resp = await _sell(client, seed, "order-1", click_id=str(click))
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "click_not_eligible"
    assert resp.json()["detail"]["clicks"] == {str(click): reason}
    assert await _balance(session_factory, seed["partner_id"]) == 0
    assert await _count(session_factory, ReferralConversion) == 0


async def test_an_ineligible_click_is_not_rescued_by_a_code(client, seed, session_factory) -> None:
    expired = await _add_click(session_factory, seed["partner_id"], seed["link_id"], _now() - timedelta(days=60))
    resp = await _sell(client, seed, "order-1", click_id=str(expired), referral_code=seed["referral_code"])
    assert resp.status_code == 422


async def test_used_click_cannot_earn_again_and_a_retry_is_a_duplicate(client, seed, session_factory, seed_click) -> None:
    first = await _sell(client, seed, "order-1", click_id=str(seed_click))
    assert first.status_code == 201 and first.json()["attribution_method"] == "click"
    replay = await _sell(client, seed, "order-2", click_id=str(seed_click))
    assert replay.status_code == 422
    assert replay.json()["detail"]["clicks"] == {str(seed_click): "already_credited"}
    assert (await _sell(client, seed, "order-1", click_id=str(seed_click))).status_code == 409
    assert await _balance(session_factory, seed["partner_id"]) == Decimal("10.00")


@pytest.mark.parametrize("model,expected", [("first_click", 1), ("last_click", 2)])
async def test_model_chooses_among_the_customers_eligible_clicks(client, seed, session_factory, model, expected) -> None:
    clicks = [
        await _add_click(session_factory, seed["partner_id"], seed["link_id"], _now() - timedelta(days=d))
        for d in (60, 3, 1)  # the oldest is outside the window
    ]
    await _set_setting(session_factory, "referral.attribution_model", model)
    resp = await _sell(client, seed, "order-1", click_ids=[str(c) for c in reversed(clicks)])
    assert resp.status_code == 201
    assert resp.json()["click_id"] == str(clicks[expected])
    assert resp.json()["attribution_model"] == model


async def test_chosen_click_decides_which_partner_is_paid(client, seed, other, session_factory) -> None:
    older = await _add_click(session_factory, seed["partner_id"], seed["link_id"], _now() - timedelta(days=2))
    newer = await _add_click(session_factory, other["partner_id"], seed["link_id"], _now() - timedelta(days=1))
    resp = await _sell(client, seed, "order-1", click_ids=[str(older), str(newer)])
    assert resp.json()["partner_id"] == str(other["partner_id"])
    assert await _balance(session_factory, seed["partner_id"]) == 0


async def test_code_sale_is_paid_without_taking_another_visitors_click(client, seed, session_factory, seed_click) -> None:
    by_code = await _sell(client, seed, "order-1", referral_code=seed["referral_code"])
    assert by_code.status_code == 201
    assert by_code.json()["click_id"] is None and by_code.json()["attribution_method"] == "code"
    # The visitor who really clicked can still be credited.
    assert (await _sell(client, seed, "order-2", click_id=str(seed_click))).json()["click_id"] == str(seed_click)


async def test_sale_without_click_or_code_is_rejected(client, seed) -> None:
    assert (await _sell(client, seed, "order-1")).status_code == 422
    assert (await _sell(client, seed, "order-1", click_ids=[])).status_code == 422


async def test_concurrent_orders_on_one_click_pay_once(client, seed, session_factory, seed_click) -> None:
    results = await asyncio.gather(*[_sell(client, seed, f"order-{i}", click_id=str(seed_click)) for i in range(8)])
    assert sorted(r.status_code for r in results) == [201] + [422] * 7
    assert await _balance(session_factory, seed["partner_id"]) == Decimal("10.00")


async def test_concurrent_same_order_for_two_partners_pays_once(client, seed, other, session_factory) -> None:
    codes = [seed["referral_code"], "OTHER123"]
    results = await asyncio.gather(*[_sell(client, seed, "order-1", referral_code=codes[i % 2]) for i in range(8)])
    assert sorted(r.status_code for r in results) == [201] + [409] * 7
    assert await _count(session_factory, Commission) == 1
    paid = [await _balance(session_factory, p) for p in (seed["partner_id"], other["partner_id"])]
    assert sorted(paid) == [Decimal("0.00"), Decimal("10.00")]


async def test_past_sale_is_checked_against_its_own_date(client, seed, session_factory) -> None:
    """The demo loader records old sales; the window is measured from the sale, not from today."""
    clicked = _now() - timedelta(days=90)
    click = await _add_click(session_factory, seed["partner_id"], seed["link_id"], clicked)
    async with session_factory() as s:
        conversion = await ReferralConversionService(s)._record(
            ConversionCreate(external_reference="old-1", conversion_value=Decimal("50.00"), click_id=click),
            as_of=clicked + timedelta(hours=2),
        )
    assert conversion.click_id == click
