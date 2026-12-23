# -----------------------------------------------------------------------------
# tests/backend/integration/test_amount_checks.py
#
# Order amounts: another currency is refused, and an unusually large order is
# recorded but held. No money, partner total or dashboard revenue moves until an
# admin approves it, and approving twice pays once.
# -----------------------------------------------------------------------------

import asyncio
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.models.audit_log import AuditLog
from app.models.partner import Partner, PartnerTier
from app.models.setting import Setting
from app.models.wallet import Transaction
from tests.backend.integration.test_business_rules import API, _wallet


async def _sell(client, seed, value="6000.00", ref="big-1", **extra):
    return await client.post(
        f"{API}/referrals/conversions",
        json={"external_reference": ref, "conversion_value": value, "referral_code": seed["referral_code"], **extra},
        headers=seed["admin_headers"],
    )


async def _commission(client, seed) -> dict:
    [item] = (await client.get(f"{API}/commissions", headers=seed["admin_headers"])).json()["items"]
    return item


async def _act(client, seed, action: str, commission_id, **body):
    return await client.post(f"{API}/commissions/{commission_id}/{action}", json=body, headers=seed["admin_headers"])


async def _decisions(client, seed, **params) -> list[dict]:
    return (await client.get(f"{API}/attribution-decisions", params=params, headers=seed["admin_headers"])).json()["items"]


async def _partner(session_factory, seed) -> Partner:
    async with session_factory() as s:
        return await s.get(Partner, seed["partner_id"])


async def _audited(session_factory, action: str) -> list[AuditLog]:
    async with session_factory() as s:
        return list((await s.execute(select(AuditLog).where(AuditLog.action == action))).scalars())


async def _set_limit(session_factory, value) -> None:
    async with session_factory() as s:
        await s.execute(update(Setting).where(Setting.key == "referral.review_above_value").values(value=value))
        await s.commit()


async def test_other_currencies_are_refused_and_logged(client, seed, session_factory) -> None:
    resp = await _sell(client, seed, "100.00", currency="EUR")
    assert resp.status_code == 422 and "USD" in resp.json()["detail"]
    assert (await _sell(client, seed, "100.00", currency="usd")).status_code == 422
    [d] = await _decisions(client, seed)
    assert (d["outcome"], d["reason"], d["currency"]) == ("rejected", "currency_not_supported", "EUR")
    assert (await _sell(client, seed, "100.00", currency="USD")).status_code == 201  # the order can still be sent correctly
    assert (await _wallet(session_factory, seed["partner_id"])).balance == Decimal("10.00")


async def test_the_merchant_api_requires_a_currency(client, seed) -> None:
    key = (await client.post(f"{API}/api-keys", json={"name": "Shop"}, headers=seed["admin_headers"])).json()["key"]
    sale = {"external_reference": "o-1", "conversion_value": "100.00", "referral_code": seed["referral_code"]}

    async def send(**extra):
        return await client.post(f"{API}/merchant/conversions", json={**sale, **extra}, headers={"X-API-Key": key})

    assert (await send()).status_code == 422
    resp = await send(currency="EUR")
    assert (resp.status_code, resp.json()["detail"]["code"]) == (422, "currency_not_supported")
    assert (await send(currency="USD")).status_code == 201


async def test_a_large_order_is_held_and_moves_nothing(client, seed, session_factory) -> None:
    assert (await _sell(client, seed)).status_code == 201
    c = await _commission(client, seed)
    assert (c["status"], Decimal(c["amount"])) == ("pending", Decimal("600.00"))
    wallet = await _wallet(session_factory, seed["partner_id"])
    assert wallet.balance == wallet.total_earned == 0
    partner = await _partner(session_factory, seed)
    assert (partner.total_referral_count, partner.total_revenue_contribution) == (0, 0)
    [d] = await _decisions(client, seed, outcome="held")
    assert (d["commission_status"], d["currency"]) == ("pending", "USD")
    dash = (await client.get(f"{API}/dashboard/admin", headers=seed["admin_headers"])).json()
    assert Decimal(dash["kpis"]["total_revenue"]) == 0 and dash["kpis"]["total_conversions"] == 0
    assert (await _sell(client, seed)).status_code == 409  # a retry is still a duplicate


@pytest.mark.parametrize(
    ("value", "limit", "status"),
    [("5000.00", 5000, "approved"), ("5000.01", 5000, "pending"), ("9999999999.99", 0, "approved")],
)
async def test_the_limit(client, seed, session_factory, value, limit, status) -> None:
    await _set_limit(session_factory, limit)
    await _sell(client, seed, value)
    assert (await _commission(client, seed))["status"] == status


async def test_approving_pays_once_even_when_clicked_twice(client, seed, session_factory) -> None:
    await _sell(client, seed)
    c = await _commission(client, seed)
    results = await asyncio.gather(*[_act(client, seed, "approve", c["id"]) for _ in range(6)])
    assert sorted(r.status_code for r in results) == [200] + [409] * 5
    wallet = await _wallet(session_factory, seed["partner_id"])
    assert wallet.balance == wallet.total_earned == Decimal("600.00")
    async with session_factory() as s:
        assert len((await s.execute(select(Transaction))).all()) == 1
    partner = await _partner(session_factory, seed)
    assert (partner.total_referral_count, partner.total_revenue_contribution) == (1, Decimal("6000.00"))
    [log] = await _audited(session_factory, "commission.approved")
    assert log.user_id == seed["admin_id"]
    dash = (await client.get(f"{API}/dashboard/admin", headers=seed["admin_headers"])).json()
    assert Decimal(dash["kpis"]["total_revenue"]) == Decimal("6000.00")


async def test_approving_checks_the_tier_but_keeps_the_original_rate(client, seed, session_factory) -> None:
    async with session_factory() as s:
        s.add(
            PartnerTier(
                id=uuid.uuid4(), name="Gold", rank_order=3, min_referral_count=0, min_revenue_contribution=Decimal("5500"),
                commission_type="percentage", commission_value=Decimal("0.20"),
            )
        )
        await s.commit()
    await _sell(client, seed)
    assert (await _partner(session_factory, seed)).tier_id == seed["bronze_tier_id"]
    c = await _commission(client, seed)
    await _act(client, seed, "approve", c["id"])
    assert (await _partner(session_factory, seed)).tier_id != seed["bronze_tier_id"]
    assert (await _wallet(session_factory, seed["partner_id"])).balance == Decimal("600.00")


async def test_rejecting_leaves_the_wallet_alone(client, seed, session_factory) -> None:
    await _sell(client, seed, "1000.00", "small-1")
    await _sell(client, seed)
    items = (await client.get(f"{API}/commissions?status=pending", headers=seed["admin_headers"])).json()["items"]
    held = items[0]["id"]
    assert (await _act(client, seed, "reverse", held)).status_code == 409  # reversing would take money never paid
    assert (await _act(client, seed, "reject", held, reason="Wrong amount")).json()["status"] == "rejected"
    for action in ("approve", "reject", "reverse"):
        assert (await _act(client, seed, action, held)).status_code == 409
    wallet = await _wallet(session_factory, seed["partner_id"])
    assert wallet.balance == wallet.total_earned == Decimal("100.00")
    [log] = await _audited(session_factory, "commission.rejected")
    assert log.new_value["reason"] == "Wrong amount"
    dash = (await client.get(f"{API}/dashboard/admin", headers=seed["admin_headers"])).json()
    assert Decimal(dash["kpis"]["total_revenue"]) == Decimal("1000.00")


async def test_an_approved_commission_can_still_be_reversed(client, seed, session_factory) -> None:
    await _sell(client, seed)
    c = await _commission(client, seed)
    await _act(client, seed, "approve", c["id"])
    assert (await _act(client, seed, "reverse", c["id"], reason="Refund")).status_code == 200
    assert (await _wallet(session_factory, seed["partner_id"])).balance == 0


async def test_only_admins_review(client, seed, session_factory) -> None:
    await _sell(client, seed)
    c = await _commission(client, seed)
    for action in ("approve", "reject"):
        url = f"{API}/commissions/{c['id']}/{action}"
        assert (await client.post(url, headers=seed["partner_headers"])).status_code == 403
        assert (await client.post(url)).status_code == 401
        assert (await _act(client, seed, action, uuid.uuid4())).status_code == 404
    assert (await _wallet(session_factory, seed["partner_id"])).balance == 0
