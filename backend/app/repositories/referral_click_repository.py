# -----------------------------------------------------------------------------
# backend/app/repositories/referral_click_repository.py
#
# Data access for the referral_clicks table. create() is append-only;
# get_many_with_usage() gives AttributionService the submitted clicks and
# whether each one is already credited to a conversion.
# -----------------------------------------------------------------------------

import uuid

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.referral import ReferralClick, ReferralConversion


class ReferralClickRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, click: ReferralClick) -> ReferralClick:
        """Append a new click row; flush so callers can compose into a transaction."""
        self.session.add(click)
        await self.session.flush()
        return click

    @staticmethod
    def _unused():
        """Clicks that have not already been credited to a conversion."""
        return ~exists().where(ReferralConversion.click_id == ReferralClick.id)

    async def get_many_with_usage(self, click_ids: list[uuid.UUID]) -> list[tuple[ReferralClick, bool]]:
        """Each click with whether it is already credited to a conversion."""
        rows = await self.session.execute(
            select(ReferralClick, ~self._unused()).where(ReferralClick.id.in_(click_ids))
        )
        return [(click, bool(used)) for click, used in rows.all()]
