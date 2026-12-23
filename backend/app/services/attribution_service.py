# -----------------------------------------------------------------------------
# backend/app/services/attribution_service.py
#
# Chooses which click is credited for a conversion (REF-005). The caller
# submits the clicks ONE customer made; a click is eligible if it is real,
# inside the attribution window and not already credited. The configured model
# then picks among the eligible ones: first_click = oldest, last_click = newest,
# by OUR recorded click time. If none is eligible, ClickNotEligibleError says
# why for each click, and the sale is rejected. Clicks are never guessed.
# -----------------------------------------------------------------------------

import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.referral import ReferralClick
from app.repositories.referral_click_repository import ReferralClickRepository
from app.services.setting_service import SettingService


class SaleRefusedError(Exception):
    """A submitted sale that will not be paid. `reason` is stored in attribution_decisions."""

    reason: str


class ClickNotEligibleError(SaleRefusedError):
    """None of the submitted clicks can be credited. `click_reasons` maps click ID to reason."""

    reason = "click_not_eligible"

    def __init__(self, click_reasons: dict[str, str]) -> None:
        super().__init__("No submitted click is eligible for attribution")
        self.click_reasons = click_reasons


class AttributionService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._click_repo = ReferralClickRepository(session)
        self._settings = SettingService(session)

    async def current_model(self) -> str:
        return await self._settings.get("referral.attribution_model")

    async def choose_click(
        self,
        click_ids: list[uuid.UUID],
        as_of: Optional[datetime] = None,
        partner_id: Optional[uuid.UUID] = None,
    ) -> ReferralClick:
        """The click to credit. partner_id limits the choice to that partner's clicks."""
        window_days = int(await self._settings.get("referral.attribution_window_days"))
        as_of = as_of or datetime.now(timezone.utc)
        window_start = as_of - timedelta(days=window_days)

        found = {click.id: (click, used) for click, used in await self._click_repo.get_many_with_usage(click_ids)}
        reasons: dict[str, str] = {}
        eligible: list[ReferralClick] = []
        for click_id in click_ids:
            click, used = found.get(click_id, (None, False))
            if click is None or click.is_synthetic:
                reasons[str(click_id)] = "unknown_click"
            elif partner_id is not None and click.partner_id != partner_id:
                continue
            elif not window_start <= click.clicked_at <= as_of:
                reasons[str(click_id)] = "outside_window"
            elif used:
                reasons[str(click_id)] = "already_credited"
            else:
                eligible.append(click)
        if not eligible:
            raise ClickNotEligibleError(reasons)
        pick = min if await self.current_model() == "first_click" else max
        return pick(eligible, key=lambda c: (c.clicked_at, c.id))
