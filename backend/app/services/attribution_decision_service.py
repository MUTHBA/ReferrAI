# -----------------------------------------------------------------------------
# backend/app/services/attribution_decision_service.py
#
# Records why each submitted sale was paid or refused.
#   * log_accepted() only flushes: it commits with the commission, so a paid
#     sale always has its decision row.
#   * log_refused() uses its own session, because the sale's transaction has
#     been rolled back. It never raises: losing a log row must not change the
#     answer the caller gets.
# -----------------------------------------------------------------------------

import logging
import uuid
from typing import Optional

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attribution_decision import AttributionDecision
from app.models.referral import ReferralConversion
from app.repositories.attribution_decision_repository import AttributionDecisionRepository
from app.schemas.referral_conversion import ConversionCreate
from app.services.setting_service import SettingService

logger = logging.getLogger(__name__)


class AttributionDecisionService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _create(self, data: ConversionCreate, user_id: Optional[uuid.UUID], **decided) -> None:
        settings = SettingService(self.session)
        await AttributionDecisionRepository(self.session).create(
            AttributionDecision(
                id=uuid.uuid4(),
                external_reference=data.external_reference,
                submitted_click_ids=[str(c) for c in data.submitted_click_ids()],
                submitted_code=data.referral_code,
                conversion_value=data.conversion_value,
                attribution_model=await settings.get("referral.attribution_model"),
                window_days=int(await settings.get("referral.attribution_window_days")),
                user_id=user_id,
                **decided,
            )
        )

    async def log_accepted(
        self, data: ConversionCreate, conversion: ReferralConversion, user_id: Optional[uuid.UUID]
    ) -> None:
        await self._create(
            data,
            user_id,
            outcome="accepted",
            partner_id=conversion.partner_id,
            chosen_click_id=conversion.click_id,
            conversion_id=conversion.id,
        )

    @classmethod
    async def log_refused(
        cls,
        data: ConversionCreate,
        user_id: Optional[uuid.UUID],
        reason: str,
        click_reasons: Optional[dict[str, str]] = None,
    ) -> None:
        # Imported here like the AI background tasks do, so tests can point it at their database.
        from app.core.database import AsyncSessionLocal

        try:
            async with AsyncSessionLocal() as session:
                await cls(session)._create(
                    data,
                    user_id,
                    outcome="duplicate" if reason == "duplicate_order" else "rejected",
                    reason=reason,
                    click_reasons=click_reasons,
                )
                await session.commit()
        except Exception:
            logger.exception("Could not log refused sale %r (%s)", data.external_reference, reason)

    async def search(self, **filters):
        return await AttributionDecisionRepository(self.session).search(**filters)
