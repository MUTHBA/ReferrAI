# -----------------------------------------------------------------------------
# backend/app/api/v1/routes/attribution_decisions.py
#
# Admin-only, read-only log of why each sale was paid or refused
# (GET /attribution-decisions). Filters: outcome and part of an order number.
# -----------------------------------------------------------------------------

from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_admin
from app.models.user import User
from app.schemas.attribution_decision import AttributionDecisionEntry, AttributionDecisionPage
from app.services.attribution_decision_service import AttributionDecisionService

router = APIRouter(prefix="/attribution-decisions", tags=["attribution-decisions"])


@router.get("", response_model=AttributionDecisionPage)
async def list_attribution_decisions(
    search: Optional[str] = Query(None, max_length=255),
    outcome: Optional[Literal["accepted", "held", "duplicate", "rejected"]] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> AttributionDecisionPage:
    rows, total = await AttributionDecisionService(db).search(
        search=search, outcome=outcome, limit=limit, offset=offset
    )
    items = [
        AttributionDecisionEntry.model_validate(decision).model_copy(
            update={
                "partner_name": partner_name,
                "submitted_by": email or (f"API key: {key_name}" if key_name else None),
                "commission_amount": commission.amount if commission else None,
                "commission_status": commission.status if commission else None,
            }
        )
        for decision, partner_name, email, key_name, commission in rows
    ]
    return AttributionDecisionPage(items=items, total=total, limit=limit, offset=offset)
