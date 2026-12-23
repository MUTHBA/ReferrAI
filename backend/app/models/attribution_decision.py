# -----------------------------------------------------------------------------
# backend/app/models/attribution_decision.py
#
# Append-only log of every sale submitted for commission: what was sent, which
# rule applied, and why it was paid or refused. Used to settle commission
# disputes. Refused sales have no ReferralConversion, so this is their only
# trace. Submitted click IDs are stored as sent (they may not exist).
# -----------------------------------------------------------------------------

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AttributionDecision(Base):
    __tablename__ = "attribution_decisions"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ('accepted', 'held', 'duplicate', 'rejected')", name="ck_attribution_decisions_outcome"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    external_reference: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    outcome: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    # Why it was refused (NULL when accepted), and the reason per click if clicks were the cause.
    reason: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    click_reasons: Mapped[Optional[dict]] = mapped_column(JSONB, nullable=True)
    # What was submitted.
    submitted_click_ids: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    submitted_code: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    conversion_value: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    # NULL only on rows written before currency was tracked.
    currency: Mapped[Optional[str]] = mapped_column(String(3), nullable=True)
    # The rule in force at that moment (settings can change later).
    attribution_model: Mapped[str] = mapped_column(String(20), nullable=False)
    window_days: Mapped[int] = mapped_column(Integer, nullable=False)
    # What was decided. NULL when refused.
    partner_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("partners.id"), nullable=True, index=True
    )
    chosen_click_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("referral_clicks.id"), nullable=True
    )
    conversion_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("referral_conversions.id"), nullable=True
    )
    # Who submitted it: an admin, or the merchant's server through an API key.
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    api_client_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("api_clients.id", name="fk_attribution_decisions_api_client_id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        server_default=text("CURRENT_TIMESTAMP"),
        index=True,
    )
