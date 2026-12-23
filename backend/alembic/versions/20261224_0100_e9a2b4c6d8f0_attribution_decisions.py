"""attribution_decisions: why each submitted sale was paid or refused

Revision ID: e9a2b4c6d8f0
Revises: d8f1a3b5c7e9
Create Date: 2026-12-24 01:00:00.000000

New append-only table. Sales recorded before this upgrade have no row, because
the reasons behind them were never stored.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e9a2b4c6d8f0"
down_revision: Union[str, None] = "d8f1a3b5c7e9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_UUID = postgresql.UUID(as_uuid=True)
_INDEXED = ("external_reference", "outcome", "partner_id", "created_at")


def upgrade() -> None:
    op.create_table(
        "attribution_decisions",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("external_reference", sa.String(255), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(50), nullable=True),
        sa.Column("click_reasons", postgresql.JSONB, nullable=True),
        sa.Column("submitted_click_ids", postgresql.JSONB, nullable=False),
        sa.Column("submitted_code", sa.Text, nullable=True),
        sa.Column("conversion_value", sa.Numeric(12, 2), nullable=False),
        sa.Column("attribution_model", sa.String(20), nullable=False),
        sa.Column("window_days", sa.Integer, nullable=False),
        sa.Column("partner_id", _UUID, sa.ForeignKey("partners.id"), nullable=True),
        sa.Column("chosen_click_id", _UUID, sa.ForeignKey("referral_clicks.id"), nullable=True),
        sa.Column("conversion_id", _UUID, sa.ForeignKey("referral_conversions.id"), nullable=True),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.CheckConstraint(
            "outcome IN ('accepted', 'duplicate', 'rejected')", name="ck_attribution_decisions_outcome"
        ),
    )
    for column in _INDEXED:
        op.create_index(f"ix_attribution_decisions_{column}", "attribution_decisions", [column])


def downgrade() -> None:
    op.drop_table("attribution_decisions")
