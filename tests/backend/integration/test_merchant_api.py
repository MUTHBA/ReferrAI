# -----------------------------------------------------------------------------
# tests/backend/integration/test_merchant_api.py
#
# Merchant API keys: only a hash is stored, a key works on /merchant and nowhere
# else, bad and revoked keys are refused, and sales sent with a key follow the
# same rules as manual ones, with the key recorded on the decision.
# -----------------------------------------------------------------------------

import asyncio
import uuid
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy import select

from app.models.api_client import ApiClient
from app.models.audit_log import AuditLog
from app.services import ai_service
from tests.backend.integration.test_business_rules import API, _wallet

KEYS = f"{API}/api-keys"
SALES = f"{API}/merchant/conversions"


@pytest_asyncio.fixture
async def key(client, seed) -> dict:
    resp = await client.post(KEYS, json={"name": " Online shop "}, headers=seed["admin_headers"])
    assert resp.status_code == 201, resp.text
    return resp.json()


async def _send(client, key: str | None, ref="order-1", **evidence):
    return await client.post(
        SALES,
        json={"external_reference": ref, "conversion_value": "100.00", "currency": "USD", **evidence},
        headers={"X-API-Key": key} if key is not None else {},
    )


async def test_key_is_shown_once_and_only_its_hash_is_stored(client, seed, key, session_factory) -> None:
    assert key["name"] == "Online shop" and key["key"].startswith(f"rai_{key['key_prefix']}_")
    [listed] = (await client.get(KEYS, headers=seed["admin_headers"])).json()
    assert "key" not in listed and "key_hash" not in listed
    secret = key["key"].split("_", 2)[2]
    async with session_factory() as s:
        row = (await s.execute(select(ApiClient))).scalar_one()
        logs = (await s.execute(select(AuditLog).where(AuditLog.action == "api_key.created"))).scalars().all()
    assert secret not in row.key_hash and len(row.key_hash) == 64
    assert len(logs) == 1 and secret not in str(logs[0].new_value)


async def test_sale_by_key_is_credited_and_the_key_is_recorded(client, seed, key, session_factory, seed_click) -> None:
    resp = await _send(client, key["key"], click_ids=[str(seed_click)])
    assert resp.status_code == 201, resp.text
    assert resp.json()["click_id"] == str(seed_click) and "partner_id" not in resp.json()
    assert (await _wallet(session_factory, seed["partner_id"])).balance == Decimal("10.00")

    [d] = (await client.get(f"{API}/attribution-decisions", headers=seed["admin_headers"])).json()["items"]
    assert d["submitted_by"] == "API key: Online shop"
    [listed] = (await client.get(KEYS, headers=seed["admin_headers"])).json()
    assert listed["last_used_at"] is not None
    async with session_factory() as s:  # not an admin action
        assert (await s.execute(select(AuditLog).where(AuditLog.action == "conversion.recorded"))).first() is None


async def test_bad_keys_are_refused(client, seed, key, seed_click) -> None:
    scheme, prefix, secret = key["key"].split("_", 2)
    wrong = [None, "", "nonsense", f"{scheme}_{prefix}_", f"{scheme}_{prefix}_{secret}x", f"{scheme}_000000000000_{secret}"]
    for bad in wrong:
        assert (await _send(client, bad, click_ids=[str(seed_click)])).status_code == 401, bad
    for headers in (seed["admin_headers"], seed["partner_headers"]):  # a login is not a key
        assert (await client.post(SALES, json={}, headers=headers)).status_code == 401


async def test_revoked_key_stops_working_and_other_keys_do_not(client, seed, key, seed_click) -> None:
    second = (await client.post(KEYS, json={"name": "New"}, headers=seed["admin_headers"])).json()
    url = f"{KEYS}/{key['id']}/revoke"
    assert (await client.post(url, headers=seed["admin_headers"])).json()["revoked_at"] is not None
    assert (await client.post(url, headers=seed["admin_headers"])).status_code == 409
    assert (await client.post(f"{KEYS}/{uuid.uuid4()}/revoke", headers=seed["admin_headers"])).status_code == 404
    assert (await _send(client, key["key"], click_ids=[str(seed_click)])).status_code == 401
    assert (await _send(client, second["key"], click_ids=[str(seed_click)])).status_code == 201


async def test_key_opens_nothing_but_the_merchant_api(client, seed, key) -> None:
    for headers in ({"X-API-Key": key["key"]}, {"Authorization": f"Bearer {key['key']}"}):
        for path in ("/api-keys", "/partners", "/settings", "/wallet", "/audit-logs"):
            assert (await client.get(f"{API}{path}", headers=headers)).status_code == 401
        assert (await client.post(f"{API}/referrals/conversions", json={}, headers=headers)).status_code == 401


async def test_only_admins_manage_keys(client, seed, key) -> None:
    h = seed["partner_headers"]
    assert (await client.get(KEYS, headers=h)).status_code == 403
    assert (await client.post(KEYS, json={"name": "x"}, headers=h)).status_code == 403
    assert (await client.post(f"{KEYS}/{key['id']}/revoke", headers=h)).status_code == 403
    assert (await client.post(KEYS, json={"name": "  "}, headers=seed["admin_headers"])).status_code == 422


async def test_refusals_have_a_code_the_merchant_can_act_on(client, seed, key, seed_click) -> None:
    fake = str(uuid.uuid4())
    resp = await _send(client, key["key"], click_ids=[fake])
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "click_not_eligible"
    assert resp.json()["detail"]["clicks"] == {fake: "unknown_click"}
    resp = await _send(client, key["key"], referral_code="NOPE0000")
    assert (resp.status_code, resp.json()["detail"]["code"]) == (404, "code_not_found")
    resp = await _send(client, key["key"])
    assert (resp.status_code, resp.json()["detail"]["code"]) == (422, "no_click_or_code")
    await _send(client, key["key"], click_ids=[str(seed_click)])
    resp = await _send(client, key["key"], click_ids=[str(seed_click)])
    assert (resp.status_code, resp.json()["detail"]["code"]) == (409, "duplicate_order")


async def test_concurrent_retries_pay_once(client, seed, key, session_factory, seed_click) -> None:
    results = await asyncio.gather(*[_send(client, key["key"], click_ids=[str(seed_click)]) for _ in range(8)])
    assert sorted(r.status_code for r in results) == [201] + [409] * 7
    assert (await _wallet(session_factory, seed["partner_id"])).balance == Decimal("10.00")


async def test_ai_crash_does_not_block_a_merchant_sale(client, seed, key, session_factory, seed_click, monkeypatch) -> None:
    async def crash(*_):
        raise RuntimeError("model crashed")

    monkeypatch.setattr(ai_service, "score_referral_quality", crash)
    assert (await _send(client, key["key"], click_ids=[str(seed_click)])).status_code == 201
    assert (await _wallet(session_factory, seed["partner_id"])).balance == Decimal("10.00")
