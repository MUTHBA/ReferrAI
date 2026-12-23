# -----------------------------------------------------------------------------
# backend/app/repositories/api_client_repository.py
#
# Data access for api_clients (merchant API keys). Callers control commit.
# -----------------------------------------------------------------------------

import uuid
from typing import Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.api_client import ApiClient


class ApiClientRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, client: ApiClient) -> ApiClient:
        self.session.add(client)
        await self.session.flush()
        return client

    async def list_all(self) -> Sequence[ApiClient]:
        rows = await self.session.execute(select(ApiClient).order_by(ApiClient.created_at.desc()))
        return rows.scalars().all()

    async def get_by_prefix(self, prefix: str) -> Optional[ApiClient]:
        return (
            await self.session.execute(select(ApiClient).where(ApiClient.key_prefix == prefix))
        ).scalar_one_or_none()

    async def get_for_update(self, client_id: uuid.UUID) -> Optional[ApiClient]:
        return (
            await self.session.execute(select(ApiClient).where(ApiClient.id == client_id).with_for_update())
        ).scalar_one_or_none()
