# -----------------------------------------------------------------------------
# backend/app/services/referral_conversion_service.py
#
# Records a referral conversion and everything that follows from it, in ONE
# database transaction (all-or-nothing):
#   1. idempotency: one real conversion per merchant order, across all partners
#   2. resolve the evidence: the customer's clicks (first/last-click, window),
#      or a referral code when no click was submitted. The partner is derived
#      from that evidence, never from the caller.
#   3. lock the partner row, check it is active, re-check the click
#   4. insert the conversion
#   5. calculate the commission (tier rate or settings defaults)
#   6. pay it: wallet credit, partner counters, tier upgrade. An order above
#      referral.review_above_value is held instead, until an admin approves it.
#   7. log the attribution decision, and an audit row for a manual sale
# A refused sale (SaleRefusedError) is rolled back, then logged separately.
# Submitted clicks that are all ineligible REJECT the sale; they never fall
# back to an unattributed (but paid) conversion. A code-only sale is paid but
# is not linked to a click, because the click could be another visitor's.
# After commit, AI quality scoring is scheduled as a background task that
# opens its own database session; it can never block or roll back the above.
# -----------------------------------------------------------------------------

import uuid
from dataclasses import dataclass
from datetime import datetime

from fastapi import BackgroundTasks
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.referral import ReferralConversion
from app.repositories.partner_repository import PartnerRepository
from app.repositories.referral_code_repository import ReferralCodeRepository
from app.repositories.referral_conversion_repository import ReferralConversionRepository
from app.schemas.referral_conversion import ConversionCreate
from app.services import ai_service
from app.services.attribution_decision_service import AttributionDecisionService
from app.services.attribution_service import AttributionService, ClickNotEligibleError, SaleRefusedError
from app.services.audit_log_service import AuditLogService
from app.services.commission_service import CommissionService
from app.services.setting_service import SettingService


class ReferralCodeNotFoundError(SaleRefusedError):
    """The submitted referral code does not exist, is inactive, or belongs to another partner."""

    reason = "code_not_found"

    def __init__(self, code: str) -> None:
        super().__init__(f"Referral code '{code}' not found or inactive for this partner")
        self.code = code


class ConversionReferenceMissingError(SaleRefusedError):
    """Neither click_id nor referral_code was given, so no partner can be derived (HTTP 422)."""

    reason = "no_click_or_code"

    def __init__(self) -> None:
        super().__init__("Either click_id or referral_code is required")


class ConversionPartnerNotFoundError(SaleRefusedError):
    reason = "partner_not_found"

    def __init__(self, partner_id: uuid.UUID) -> None:
        super().__init__(f"Partner {partner_id} not found")
        self.partner_id = partner_id


class ConversionPartnerInactiveError(SaleRefusedError):
    reason = "partner_inactive"

    def __init__(self, partner_id: uuid.UUID, status: str) -> None:
        super().__init__(f"Partner {partner_id} is {status}; conversions cannot be credited")
        self.partner_id = partner_id


class DuplicateConversionError(SaleRefusedError):
    """This merchant order was already recorded, for any partner (HTTP 409)."""

    reason = "duplicate_order"

    def __init__(self, external_reference: str) -> None:
        super().__init__(f"A conversion with reference '{external_reference}' already exists")
        self.external_reference = external_reference


class CurrencyNotSupportedError(SaleRefusedError):
    """The amount is not in the platform's currency (HTTP 422). Amounts are never converted."""

    reason = "currency_not_supported"

    def __init__(self, currency: str, expected: str) -> None:
        super().__init__(f"Orders must be in {expected}, not {currency}")


@dataclass(frozen=True)
class Submitter:
    """Who sent the sale: an admin by hand, or the merchant's server. Neither for the demo loader."""

    user_id: uuid.UUID | None = None
    api_client_id: uuid.UUID | None = None
    ip_address: str | None = None


class ReferralConversionService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.conversion_repo = ReferralConversionRepository(session)

    async def record_conversion(
        self,
        data: ConversionCreate,
        background_tasks: BackgroundTasks,
        submitter: Submitter = Submitter(),
    ) -> ReferralConversion:
        try:
            conversion = await self._record(data, submitter=submitter)
        except SaleRefusedError as exc:
            await self.session.rollback()
            if isinstance(exc, ClickNotEligibleError) and await self.conversion_repo.get_by_reference(
                data.external_reference
            ):
                # A simultaneous request for the SAME order used the click first. The
                # order is paid, so the caller must hear "duplicate", not "refused".
                exc = DuplicateConversionError(data.external_reference)
            await AttributionDecisionService.log_refused(
                data, submitter, exc.reason, getattr(exc, "click_reasons", None)
            )
            raise exc
        except Exception:
            await self.session.rollback()
            raise

        background_tasks.add_task(
            ai_service.run_in_new_session, ai_service.score_referral_quality, conversion.id
        )
        return conversion

    async def _record(
        self,
        data: ConversionCreate,
        as_of: datetime | None = None,
        submitter: Submitter = Submitter(),
    ) -> ReferralConversion:
        """`as_of` is when the sale happened; only the demo loader sets it (past sales)."""
        # 1. Idempotency comes first, so a retry is reported as a duplicate
        #    rather than as "click already credited".
        if await self.conversion_repo.get_by_reference(data.external_reference):
            raise DuplicateConversionError(data.external_reference)

        currency = await SettingService(self.session).get("referral.currency")
        if data.currency is not None and data.currency != currency:
            raise CurrencyNotSupportedError(data.currency, currency)

        # 2. Evidence: the customer's own clicks, else a referral code.
        code_row = None
        if data.referral_code:
            code_row = await ReferralCodeRepository(self.session).get_by_code(data.referral_code)
            if code_row is None or not code_row.is_active:
                raise ReferralCodeNotFoundError(data.referral_code)

        attribution = AttributionService(self.session)
        click_ids = data.submitted_click_ids()
        click = None
        if click_ids:
            click = await attribution.choose_click(click_ids, as_of=as_of)
            partner_id = click.partner_id
            if code_row is not None and code_row.partner_id != partner_id:
                raise ReferralCodeNotFoundError(data.referral_code)
        elif code_row is not None:
            partner_id = code_row.partner_id
        else:
            raise ConversionReferenceMissingError()

        # 3. The row lock serialises this partner's conversions, so choosing the
        #    click again under it sees every click credited in the meantime.
        partner = await PartnerRepository(self.session).get_by_id(partner_id, for_update=True)
        if partner is None:
            raise ConversionPartnerNotFoundError(partner_id)
        if partner.status != "active":
            raise ConversionPartnerInactiveError(partner_id, partner.status)
        if click is not None:
            click = await attribution.choose_click(click_ids, as_of=as_of, partner_id=partner_id)

        # 4. Conversion row. The unique indexes are the last line of defence
        #    against concurrent requests (e.g. one order sent for two partners).
        conversion = ReferralConversion(
            id=uuid.uuid4(),
            partner_id=partner.id,
            external_reference=data.external_reference,
            click_id=click.id if click else None,
            referral_link_id=click.referral_link_id if click else None,
            referral_code_id=code_row.id if code_row else None,
            conversion_value=data.conversion_value,
            attribution_model=await attribution.current_model(),
            attribution_method="click" if click else "code",
            is_synthetic=False,
        )
        try:
            await self.conversion_repo.create(conversion)
        except IntegrityError as exc:
            message = str(exc.orig)
            if "external_ref" in message:
                raise DuplicateConversionError(data.external_reference) from exc
            if click is not None and "uq_referral_conversions_click" in message:
                raise ClickNotEligibleError({str(conversion.click_id): "already_credited"}) from exc
            raise

        # 5-6. Commission at the partner's CURRENT tier, paid now unless it is held for review.
        commission_service = CommissionService(self.session)
        commission = await commission_service.calculate_for_conversion(conversion, partner)
        if commission.status != "pending":
            await commission_service.pay(commission, conversion, partner)

        # 7. Why it was paid or held, and who recorded it, in the same transaction.
        await AttributionDecisionService(self.session).log_accepted(data, conversion, commission, submitter)
        if submitter.user_id is not None:
            await AuditLogService(self.session).log(
                user_id=submitter.user_id,
                action="conversion.recorded",
                entity_type="conversion",
                entity_id=conversion.id,
                new_value={
                    "order": conversion.external_reference,
                    "order_amount": conversion.conversion_value,
                    "commission_amount": commission.amount,
                    "commission_status": commission.status,
                    "attributed_by": conversion.attribution_method,
                },
                ip_address=submitter.ip_address,
            )

        await self.session.commit()
        return conversion

    async def usage_counts(self, partner_id: uuid.UUID):
        return await self.conversion_repo.usage_counts(partner_id)

    async def list_for_partner_with_quality(self, partner_id: uuid.UUID, limit: int = 200, offset: int = 0):
        return await self.conversion_repo.list_for_partner_with_quality(partner_id, limit, offset)
