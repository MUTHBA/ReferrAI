# -----------------------------------------------------------------------------
# backend/app/schemas/attribution_decision.py
#
# Response schemas for the admin sale decisions page (GET /attribution-decisions).
# -----------------------------------------------------------------------------

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict


class AttributionDecisionEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    created_at: datetime
    external_reference: str
    outcome: str
    reason: Optional[str] = None
    click_reasons: Optional[dict[str, str]] = None
    submitted_click_ids: list[str]
    submitted_code: Optional[str] = None
    conversion_value: Decimal
    currency: Optional[str] = None
    attribution_model: str
    window_days: int
    partner_id: Optional[uuid.UUID] = None
    chosen_click_id: Optional[uuid.UUID] = None
    conversion_id: Optional[uuid.UUID] = None
    partner_name: Optional[str] = None
    submitted_by: Optional[str] = None
    commission_amount: Optional[Decimal] = None
    commission_status: Optional[str] = None


class AttributionDecisionPage(BaseModel):
    items: list[AttributionDecisionEntry]
    total: int
    limit: int
    offset: int
