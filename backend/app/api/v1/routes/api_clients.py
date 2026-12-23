# -----------------------------------------------------------------------------
# backend/app/api/v1/routes/api_clients.py
#
# Admin-only management of merchant API keys (/api-keys): list, create, revoke.
# The full key appears once, in the create response.
# -----------------------------------------------------------------------------

import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import client_ip, require_admin
from app.models.user import User
from app.schemas.api_client import ApiClientCreate, ApiClientCreated, ApiClientResponse
from app.services.api_client_service import ApiClientNotFoundError, ApiClientRevokedError, ApiClientService

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


@router.get("", response_model=list[ApiClientResponse])
async def list_api_keys(
    _: User = Depends(require_admin), db: AsyncSession = Depends(get_db)
) -> list[ApiClientResponse]:
    return [ApiClientResponse.model_validate(c) for c in await ApiClientService(db).list_all()]


@router.post("", response_model=ApiClientCreated, status_code=status.HTTP_201_CREATED)
async def create_api_key(
    payload: ApiClientCreate,
    request: Request,
    response: Response,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> ApiClientCreated:
    client, key = await ApiClientService(db).create(payload.name, admin.id, client_ip(request))
    response.headers["Cache-Control"] = "no-store"
    return ApiClientCreated(**ApiClientResponse.model_validate(client).model_dump(), key=key)


@router.post("/{client_id}/revoke", response_model=ApiClientResponse)
async def revoke_api_key(
    client_id: uuid.UUID,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> ApiClientResponse:
    try:
        client = await ApiClientService(db).revoke(client_id, admin.id, client_ip(request))
    except ApiClientNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ApiClientRevokedError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    return ApiClientResponse.model_validate(client)
