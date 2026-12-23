# -----------------------------------------------------------------------------
# backend/app/models/commission.py
#
# ORM model for the `commissions` table — the auto-calculated earnings record
# created by the service layer immediately after each ReferralConversion is
# recorded. The unique constraint on conversion_id ensures exactly one commission
# per conversion. tier_id is snapshotted at calculation time so historical
# earnings remain accurate even if a partner's tier changes later. Status
# lifecycle: approved (default) → paid → reversed. An unusually large order
# starts as pending (held, not in the wallet) → approved or rejected.
# -----------------------------------------------------------------------------

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Commission(Base):
    __tablename__ = "commissions"
    __table_args__ = (
        CheckConstraint(
            "commission_type IN ('percentage', 'fixed', 'tier_based')",
            name="ck_commissions_commission_type",
        ),
        CheckConstraint(
            "status IN ('pending', 'approved', 'paid', 'reversed', 'rejected')",
            name="ck_commissions_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    partner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("partners.id"), nullable=False, index=True
    )
    conversion_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("referral_conversions.id"),
        nullable=False,
        unique=True,
        index=True,
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    commission_type: Mapped[str] = mapped_column(String(20), nullable=False)
    tier_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("partner_tiers.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="approved",
        server_default=text("'approved'"),
        index=True,
    )
    calculated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("CURRENT_TIMESTAMP"),
        index=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("CURRENT_TIMESTAMP"),
        onupdate=lambda: datetime.now(timezone.utc),
    )
