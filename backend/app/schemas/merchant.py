# -----------------------------------------------------------------------------
# backend/app/schemas/merchant.py
#
# What the merchant's server gets back for a recorded sale. Partner and
# commission details are left out: they are between ReferrAI and the partner.
# -----------------------------------------------------------------------------

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict


class MerchantConversionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    external_reference: str
    conversion_value: Decimal
    attribution_method: Optional[str]
    click_id: Optional[uuid.UUID]
    converted_at: datetime
