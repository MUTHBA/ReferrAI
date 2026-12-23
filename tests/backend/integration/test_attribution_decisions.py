# -----------------------------------------------------------------------------
# tests/backend/integration/test_attribution_decisions.py
#
# Every submitted sale leaves one decision row saying why it was paid or
# refused; logging a refusal can never change the response; manual sales are
# audited; and the log is admin-only and searchable by order number.
# -----------------------------------------------------------------------------

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.models.attribution_decision import AttributionDecision
from app.models.audit_log import AuditLog
from app.models.partner import Partner
from app.models.referral import ReferralConversion
from app.repositories.attribution_decision_repository import AttributionDecisionRepository
from tests.backend.integration.test_business_rules import API, _add_click, _now, _wallet

URL = f"{API}/attribution-decisions"


async def _sell(client, seed, ref, **evidence):
    return await client.post(
        f"{API}/referrals/conversions",
        json={"external_reference": ref, "conversion_value": "100.00", **evidence},
        headers=seed["admin_headers"],
    )


async def _decisions(client, seed, **params) -> list[dict]:
    resp = await client.get(URL, params=params, headers=seed["admin_headers"])
    assert resp.status_code == 200, resp.text
    return resp.json()["items"]


async def test_paid_sale_logs_the_evidence_rule_and_payment(client, seed, session_factory, seed_click) -> None:
    older = await _add_click(session_factory, seed["partner_id"], seed["link_id"], _now() - timedelta(days=2))
    sale = await _sell(client, seed, "order-1", click_ids=[str(older), str(seed_click)])
    [d] = await _decisions(client, seed)
    assert (d["outcome"], d["reason"]) == ("accepted", None)
    assert d["submitted_click_ids"] == [str(older), str(seed_click)]
    assert d["chosen_click_id"] == str(seed_click) and d["conversion_id"] == sale.json()["id"]
    assert (d["attribution_model"], d["window_days"]) == ("last_click", 30)
    assert d["partner_name"] == "Test Partner" and d["submitted_by"] == "admin@test.referrai"
    assert Decimal(d["commission_amount"]) == Decimal("10.00")


async def test_each_refusal_is_logged_with_its_reason(client, seed, session_factory, seed_click) -> None:
    expired = await _add_click(session_factory, seed["partner_id"], seed["link_id"], _now() - timedelta(days=60))
    fake = str(uuid.uuid4())
    await _sell(client, seed, "old-click", click_ids=[str(expired), fake])
    await _sell(client, seed, "bad-code", referral_code="NOPE0000")
    await _sell(client, seed, "nothing")
    await _sell(client, seed, "paid", click_id=str(seed_click))
    await _sell(client, seed, "paid", click_id=str(seed_click))
    async with session_factory() as s:
        await s.execute(update(Partner).where(Partner.id == seed["partner_id"]).values(status="suspended"))
        await s.commit()
    await _sell(client, seed, "suspended", referral_code=seed["referral_code"])

    rows = {(d["external_reference"], d["outcome"]): d for d in await _decisions(client, seed)}
    assert {k: d["reason"] for k, d in rows.items()} == {
        ("old-click", "rejected"): "click_not_eligible",
        ("bad-code", "rejected"): "code_not_found",
        ("nothing", "rejected"): "no_click_or_code",
        ("paid", "accepted"): None,
        ("paid", "duplicate"): "duplicate_order",
        ("suspended", "rejected"): "partner_inactive",
    }
    assert rows["old-click", "rejected"]["click_reasons"] == {str(expired): "outside_window", fake: "unknown_click"}
    assert rows["old-click", "rejected"]["conversion_id"] is None


async def test_failing_to_log_a_refusal_does_not_change_the_response(client, seed, monkeypatch) -> None:
    async def broken(self, decision):
        raise RuntimeError("log table unavailable")

    monkeypatch.setattr(AttributionDecisionRepository, "create", broken)
    assert (await _sell(client, seed, "order-1", referral_code="NOPE0000")).status_code == 404


async def test_paid_sale_and_its_decision_commit_together(client, seed, session_factory, seed_click, monkeypatch) -> None:
    async def broken(self, decision):
        raise RuntimeError("log table unavailable")

    monkeypatch.setattr(AttributionDecisionRepository, "create", broken)
    with pytest.raises(RuntimeError):
        await _sell(client, seed, "order-1", click_id=str(seed_click))
    async with session_factory() as s:
        assert (await s.execute(select(ReferralConversion))).first() is None
    assert (await _wallet(session_factory, seed["partner_id"])).balance == 0


async def test_manual_sale_writes_an_audit_row(client, seed, session_factory, seed_click) -> None:
    sale = await _sell(client, seed, "order-1", click_id=str(seed_click))
    await _sell(client, seed, "order-1", click_id=str(seed_click))  # a refused sale changes nothing, so no audit row
    async with session_factory() as s:
        [log] = (await s.execute(select(AuditLog).where(AuditLog.action == "conversion.recorded"))).scalars().all()
    assert log.user_id == seed["admin_id"] and str(log.entity_id) == sale.json()["id"]
    assert log.new_value["order"] == "order-1" and log.new_value["commission_amount"] == 10.0
    page = (await client.get(f"{API}/audit-logs?action=conversion.recorded", headers=seed["admin_headers"])).json()
    assert page["items"][0]["partner_name"] == "Test Partner"


async def test_search_filter_paging_and_access(client, seed, session_factory) -> None:
    for ref in ("shop-1", "shop-2", "other_3"):
        await _sell(client, seed, ref, referral_code=seed["referral_code"])
    await _sell(client, seed, "shop-9", referral_code="NOPE0000")
    assert [d["external_reference"] for d in await _decisions(client, seed, search="shop")] == ["shop-9", "shop-2", "shop-1"]
    assert [d["external_reference"] for d in await _decisions(client, seed, search="_")] == ["other_3"]
    assert [d["external_reference"] for d in await _decisions(client, seed, outcome="rejected")] == ["shop-9"]
    page = (await client.get(URL, params={"limit": 1, "offset": 1}, headers=seed["admin_headers"])).json()
    assert page["total"] == 4 and len(page["items"]) == 1
    assert (await client.get(URL, headers=seed["partner_headers"])).status_code == 403
    assert (await client.get(URL)).status_code == 401
    async with session_factory() as s:
        assert len((await s.execute(select(AttributionDecision))).all()) == 4
