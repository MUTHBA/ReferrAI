# -----------------------------------------------------------------------------
# backend/app/schemas/api_client.py
#
# Schemas for managing merchant API keys. Only ApiClientCreated carries the
# full key, and only in the response that creates it.
# -----------------------------------------------------------------------------

import uuid
from datetime import datetime
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, StringConstraints


class ApiClientCreate(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class ApiClientResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    key_prefix: str
    created_at: datetime
    last_used_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None


class ApiClientCreated(ApiClientResponse):
    key: str
