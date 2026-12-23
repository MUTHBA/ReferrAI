# -----------------------------------------------------------------------------
# backend/app/repositories/attribution_decision_repository.py
#
# Append-only data access for attribution_decisions: create() plus the admin
# search. Rows are never updated or deleted. Callers control commit.
# -----------------------------------------------------------------------------

from typing import Optional, Sequence

from sqlalchemy import Row, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.api_client import ApiClient
from app.models.attribution_decision import AttributionDecision
from app.models.commission import Commission
from app.models.partner import Partner
from app.models.user import User


class AttributionDecisionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, decision: AttributionDecision) -> AttributionDecision:
        self.session.add(decision)
        await self.session.flush()
        return decision

    async def search(
        self, *, search: Optional[str], outcome: Optional[str], limit: int, offset: int
    ) -> tuple[Sequence[Row], int]:
        """(AttributionDecision, partner name, admin email, API key name, Commission) rows, newest first, plus the total."""
        where = []
        if outcome:
            where.append(AttributionDecision.outcome == outcome)
        if search and search.strip():
            where.append(AttributionDecision.external_reference.icontains(search.strip(), autoescape=True))
        total = (
            await self.session.execute(select(func.count()).select_from(AttributionDecision).where(*where))
        ).scalar_one()
        rows = await self.session.execute(
            select(AttributionDecision, Partner.name, User.email, ApiClient.name, Commission)
            .outerjoin(Partner, Partner.id == AttributionDecision.partner_id)
            .outerjoin(User, User.id == AttributionDecision.user_id)
            .outerjoin(ApiClient, ApiClient.id == AttributionDecision.api_client_id)
            .outerjoin(Commission, Commission.conversion_id == AttributionDecision.conversion_id)
            .where(*where)
            .order_by(AttributionDecision.created_at.desc(), AttributionDecision.id)
            .limit(limit)
            .offset(offset)
        )
        return rows.all(), int(total)
