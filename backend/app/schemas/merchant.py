# -----------------------------------------------------------------------------
# backend/app/schemas/merchant.py
#
# What the merchant's server sends (a sale, with its currency spelled out) and
# gets back. Partner and commission details are left out of the answer: they are
# between ReferrAI and the partner.
# -----------------------------------------------------------------------------

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.referral_conversion import ConversionCreate


class MerchantConversionCreate(ConversionCreate):
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class MerchantConversionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    external_reference: str
    conversion_value: Decimal
    attribution_method: Optional[str]
    click_id: Optional[uuid.UUID]
    converted_at: datetime
