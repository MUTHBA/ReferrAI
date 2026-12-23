# -----------------------------------------------------------------------------
# backend/app/services/api_client_service.py
#
# Creates, checks and revokes merchant API keys: rai_<prefix>_<secret>.
# The full key is returned once, by create(), and cannot be shown again.
# Creating and revoking write audit rows; the key itself is never logged.
# -----------------------------------------------------------------------------

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional, Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.api_client import ApiClient
from app.repositories.api_client_repository import ApiClientRepository
from app.services.audit_log_service import AuditLogService

_SCHEME = "rai"
# last_used_at is for spotting unused keys, so it need not be written on every request.
_LAST_USED_PRECISION = timedelta(minutes=1)


class ApiClientNotFoundError(Exception):
    def __init__(self) -> None:
        super().__init__("API key not found")


class ApiClientRevokedError(Exception):
    def __init__(self) -> None:
        super().__init__("This API key is already revoked")


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class ApiClientService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ApiClientRepository(session)

    async def list_all(self) -> Sequence[ApiClient]:
        return await self.repo.list_all()

    async def create(self, name: str, admin_id: uuid.UUID, ip_address: Optional[str]) -> tuple[ApiClient, str]:
        """Returns the client and the full key. The key is not recoverable later."""
        prefix = secrets.token_hex(6)
        key = f"{_SCHEME}_{prefix}_{secrets.token_urlsafe(32)}"
        client = await self.repo.create(
            ApiClient(id=uuid.uuid4(), name=name, key_prefix=prefix, key_hash=_hash(key), created_by=admin_id)
        )
        await self._audit("api_key.created", client, admin_id, ip_address)
        await self.session.commit()
        return client, key

    async def revoke(self, client_id: uuid.UUID, admin_id: uuid.UUID, ip_address: Optional[str]) -> ApiClient:
        client = await self.repo.get_for_update(client_id)
        if client is None:
            raise ApiClientNotFoundError()
        if client.revoked_at is not None:
            raise ApiClientRevokedError()
        client.revoked_at = datetime.now(timezone.utc)
        await self._audit("api_key.revoked", client, admin_id, ip_address)
        await self.session.commit()
        return client

    async def authenticate(self, key: str) -> Optional[ApiClient]:
        """The active client for this key, or None. Never says which part was wrong."""
        parts = key.split("_", 2)  # the secret itself may contain "_"
        if len(parts) != 3 or parts[0] != _SCHEME or "\x00" in key:
            return None
        client = await self.repo.get_by_prefix(parts[1])
        if client is None or not hmac.compare_digest(client.key_hash, _hash(key)) or client.revoked_at is not None:
            return None
        now = datetime.now(timezone.utc)
        if client.last_used_at is None or now - client.last_used_at > _LAST_USED_PRECISION:
            client.last_used_at = now
            await self.session.commit()
        return client

    async def _audit(self, action: str, client: ApiClient, admin_id: uuid.UUID, ip_address: Optional[str]) -> None:
        await AuditLogService(self.session).log(
            user_id=admin_id,
            action=action,
            entity_type="api_client",
            entity_id=client.id,
            new_value={"name": client.name, "key_starts_with": f"{_SCHEME}_{client.key_prefix}"},
            ip_address=ip_address,
        )
