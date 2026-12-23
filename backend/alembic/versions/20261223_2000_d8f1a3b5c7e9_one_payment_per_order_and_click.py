"""one payment per order and per click; record how a sale was attributed

Revision ID: d8f1a3b5c7e9
Revises: c3d5e7f9b2a4
Create Date: 2026-12-23 20:00:00.000000

  * uq_referral_conversions_real_external_ref: a merchant order is recorded once
    across ALL partners (previously once per partner).
  * uq_referral_conversions_click: a click earns at most one commission.
  * referral_conversions.attribution_method ('click' | 'code').

The upgrade stops, changing nothing, if existing sales already break either
rule. Which sale to keep is a decision about money, so an admin must resolve it.

Backfill: rows with a referral code become 'code' even when they have a click,
because the old code linked an unrelated click to code sales. Other rows with a
click become 'click'. Rows with neither stay NULL: they were paid on a click
that was expired or already used.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d8f1a3b5c7e9"
down_revision: Union[str, None] = "c3d5e7f9b2a4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _refuse_duplicates(column: str, condition: str, what: str, fix: str) -> None:
    rows = op.get_bind().execute(
        sa.text(
            f"SELECT {column}, count(*) FROM referral_conversions WHERE {condition} "
            f"GROUP BY {column} HAVING count(*) > 1 ORDER BY {column}"
        )
    ).all()
    if rows:
        sample = ", ".join(f"{value} ({count} sales)" for value, count in rows[:10])
        raise RuntimeError(
            f"{len(rows)} {what} are recorded on more than one sale, so this upgrade cannot continue. "
            f"Keep one sale, reverse the commissions of the others, then {fix}. First ones: {sample}"
        )


def upgrade() -> None:
    _refuse_duplicates("external_reference", "is_synthetic = false", "order references",
                       "give those a different external_reference (e.g. add '-reversed')")
    _refuse_duplicates("click_id", "click_id IS NOT NULL", "clicks", "set their click_id to NULL")

    op.create_index(
        "uq_referral_conversions_real_external_ref", "referral_conversions", ["external_reference"],
        unique=True, postgresql_where=sa.text("is_synthetic = false"),
    )
    op.create_index(
        "uq_referral_conversions_click", "referral_conversions", ["click_id"],
        unique=True, postgresql_where=sa.text("click_id IS NOT NULL"),
    )

    op.add_column("referral_conversions", sa.Column("attribution_method", sa.String(20), nullable=True))
    op.execute(
        "UPDATE referral_conversions SET attribution_method = "
        "CASE WHEN referral_code_id IS NOT NULL THEN 'code' WHEN click_id IS NOT NULL THEN 'click' END"
    )
    op.create_check_constraint(
        "ck_referral_conversions_attribution_method", "referral_conversions",
        "attribution_method IN ('click', 'code')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_referral_conversions_attribution_method", "referral_conversions", type_="check")
    op.drop_column("referral_conversions", "attribution_method")
    op.drop_index("uq_referral_conversions_click", table_name="referral_conversions")
    op.drop_index("uq_referral_conversions_real_external_ref", table_name="referral_conversions")
