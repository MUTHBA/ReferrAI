# -----------------------------------------------------------------------------
# backend/app/api/v1/routes/merchant.py
#
# Server-to-server API for the merchant (X-API-Key, no user login).
# POST /merchant/conversions records a sale through the same service as the
# admin form. Every refusal has one shape: {"code", "message"[, "clicks"]}.
# Guide for the merchant: docs/MERCHANT_API.md.
# -----------------------------------------------------------------------------

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import client_ip, require_api_client
from app.models.api_client import ApiClient
from app.schemas.merchant import MerchantConversionResponse
from app.schemas.referral_conversion import ConversionCreate
from app.services.attribution_service import SaleRefusedError
from app.services.referral_conversion_service import ReferralConversionService, Submitter

router = APIRouter(prefix="/merchant", tags=["merchant"])

# Anything not listed is 422: the sale itself cannot be credited.
_STATUS = {
    "duplicate_order": status.HTTP_409_CONFLICT,
    "code_not_found": status.HTTP_404_NOT_FOUND,
}


@router.post("/conversions", response_model=MerchantConversionResponse, status_code=status.HTTP_201_CREATED)
async def submit_conversion(
    payload: ConversionCreate,
    request: Request,
    background_tasks: BackgroundTasks,
    client: ApiClient = Depends(require_api_client),
    db: AsyncSession = Depends(get_db),
) -> MerchantConversionResponse:
    submitter = Submitter(api_client_id=client.id, ip_address=client_ip(request))
    try:
        conversion = await ReferralConversionService(db).record_conversion(payload, background_tasks, submitter)
    except SaleRefusedError as exc:
        detail = {"code": exc.reason, "message": str(exc)}
        if hasattr(exc, "click_reasons"):
            detail["clicks"] = exc.click_reasons
        raise HTTPException(status_code=_STATUS.get(exc.reason, status.HTTP_422_UNPROCESSABLE_ENTITY), detail=detail)
    return MerchantConversionResponse.model_validate(conversion)
