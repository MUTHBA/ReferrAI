# -----------------------------------------------------------------------------
# tests/backend/integration/test_click_redirect.py
#
# The redirect carries the click ID to the shop's own websites and nowhere else,
# leaves the rest of the address alone, and always redirects even if adding the
# ID fails. A sale sent with that ID is credited to the click.
# -----------------------------------------------------------------------------

import uuid
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select, update

from app.models.partner import Partner
from app.models.referral import ReferralClick
from app.repositories.referral_click_repository import ReferralClickRepository
from app.services.referral_click_service import with_click_id
from app.services.setting_service import SettingService
from tests.backend.integration.test_business_rules import API, _set_setting

ID = uuid.UUID("4f0c6a0e-6f0b-4b8e-9a53-0f3f0a6f5a11")
HOSTS = ["shop.example.com"]
HOSTS_URL = f"{API}/settings/referral.merchant_hosts"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://shop.example.com", f"https://shop.example.com?rai_click_id={ID}"),
        ("https://SHOP.example.com:8443/a?x=1#top", f"https://SHOP.example.com:8443/a?x=1&rai_click_id={ID}#top"),
        # The shop's own parameters are not re-encoded.
        ("https://shop.example.com/?q=a%20b&flag&r=x/y", f"https://shop.example.com/?q=a%20b&flag&r=x/y&rai_click_id={ID}"),
        # An ID the partner put in the link is replaced, however it is written.
        ("https://shop.example.com/?rai_click_id=old&rai%5Fclick_id=x&a=1", f"https://shop.example.com/?a=1&rai_click_id={ID}"),
    ],
)
def test_the_id_is_added_without_touching_the_rest(url, expected) -> None:
    assert with_click_id(url, ID, HOSTS) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://other.example.com/",
        "https://example.com/",
        "https://shop.example.com.evil.test/",
        "https://evil.test/?u=shop.example.com",
        "https://shop.example.com@evil.test/",
        "https://evil.test\\@shop.example.com/",  # browsers open evil.test
        "https://user@shop.example.com/",
    ],
)
def test_other_sites_never_get_the_id(url) -> None:
    assert with_click_id(url, ID, HOSTS) == url


async def _follow(client, seed):
    resp = await client.get(f"/r/{seed['link_slug']}", follow_redirects=False)
    assert resp.status_code == 302 and resp.headers["cache-control"] == "no-store"
    return resp.headers["location"]


async def test_off_until_a_website_is_added_then_each_visit_gets_its_own_id(client, seed, session_factory) -> None:
    assert await _follow(client, seed) == "https://example.com/landing"
    resp = await client.put(HOSTS_URL, json={"value": ["example.com"]}, headers=seed["admin_headers"])
    assert resp.status_code == 200, resp.text
    ids = [parse_qs(urlsplit(await _follow(client, seed)).query)["rai_click_id"][0] for _ in range(2)]
    assert ids[0] != ids[1]
    async with session_factory() as s:
        assert {uuid.UUID(i) for i in ids} <= set((await s.execute(select(ReferralClick.id))).scalars())


async def test_click_then_purchase_credits_that_click(client, seed, session_factory) -> None:
    await _set_setting(session_factory, "referral.merchant_hosts", ["example.com"])
    click_id = parse_qs(urlsplit(await _follow(client, seed)).query)["rai_click_id"][0]
    key = (await client.post(f"{API}/api-keys", json={"name": "Shop"}, headers=seed["admin_headers"])).json()["key"]
    sale = await client.post(
        f"{API}/merchant/conversions",
        json={"external_reference": "o-1", "conversion_value": "100.00", "currency": "USD", "click_ids": [click_id]},
        headers={"X-API-Key": key},
    )
    assert sale.status_code == 201 and sale.json()["click_id"] == click_id


async def test_no_id_when_the_click_was_not_recorded(client, seed, session_factory, monkeypatch) -> None:
    await _set_setting(session_factory, "referral.merchant_hosts", ["example.com"])

    async def broken(self, click):
        raise RuntimeError("database unavailable")

    with monkeypatch.context() as m:
        m.setattr(ReferralClickRepository, "create", broken)
        assert await _follow(client, seed) == "https://example.com/landing"
    async with session_factory() as s:
        await s.execute(update(Partner).where(Partner.id == seed["partner_id"]).values(status="suspended"))
        await s.commit()
    assert await _follow(client, seed) == "https://example.com/landing"


async def test_the_visitor_is_redirected_even_if_the_setting_cannot_be_read(client, seed, session_factory, monkeypatch) -> None:
    real_get = SettingService.get

    async def broken(self, key, *args):
        if key == "referral.merchant_hosts":
            raise RuntimeError("settings unavailable")
        return await real_get(self, key, *args)

    monkeypatch.setattr(SettingService, "get", broken)
    assert await _follow(client, seed) == "https://example.com/landing"
    async with session_factory() as s:
        assert len((await s.execute(select(ReferralClick))).all()) == 1  # the click still counts


async def test_website_names_are_cleaned_and_checked(client, seed) -> None:
    async def save(value):
        return await client.put(HOSTS_URL, json={"value": value}, headers=seed["admin_headers"])

    resp = await save([" Shop.Example.com ", "shop.example.com.", "a.test"])
    assert resp.json()["value"] == ["a.test", "shop.example.com"]
    for bad in (["https://shop.example.com"], ["shop.example.com/x"], ["*.example.com"], ["a.test:80"], [""], [1], "a.test"):
        assert (await save(bad)).status_code == 422, bad
    assert (await save([])).json()["value"] == []
