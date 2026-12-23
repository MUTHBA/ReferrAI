"""amount checks: order currency, and holding unusually large orders

Revision ID: a1c4d6e8f0b2
Revises: f0b3c5d7e9a1
Create Date: 2026-12-24 03:00:00.000000

Adds the settings referral.currency and referral.review_above_value, commission
status 'rejected', decision outcome 'held' and attribution_decisions.currency.
"""

import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a1c4d6e8f0b2"
down_revision: Union[str, None] = "f0b3c5d7e9a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_settings = sa.table(
    "settings",
    sa.column("id", postgresql.UUID(as_uuid=True)),
    sa.column("key", sa.String),
    sa.column("value", postgresql.JSONB),
    sa.column("description", sa.Text),
)
_NEW = {
    "referral.currency": (
        "USD",
        "Currency of every order amount. Sales sent in any other currency are refused.",
    ),
    "referral.review_above_value": (
        5000.0,
        "Orders above this value are held: no commission is paid until an admin approves (0 disables).",
    ),
}


def _replace_check(name: str, table: str, condition: str) -> None:
    op.drop_constraint(name, table, type_="check")
    op.create_check_constraint(name, table, condition)


def upgrade() -> None:
    _replace_check(
        "ck_commissions_status", "commissions", "status IN ('pending', 'approved', 'paid', 'reversed', 'rejected')"
    )
    _replace_check(
        "ck_attribution_decisions_outcome",
        "attribution_decisions",
        "outcome IN ('accepted', 'held', 'duplicate', 'rejected')",
    )
    op.add_column("attribution_decisions", sa.Column("currency", sa.String(3), nullable=True))
    existing = set(op.get_bind().execute(sa.text("SELECT key FROM settings")).scalars())
    op.bulk_insert(
        _settings,
        [
            {"id": uuid.uuid4(), "key": key, "value": value, "description": description}
            for key, (value, description) in _NEW.items()
            if key not in existing
        ],
    )


def downgrade() -> None:
    # The previous version takes money from the wallet when a held commission is reversed.
    held = op.get_bind().execute(sa.text("SELECT count(*) FROM commissions WHERE status = 'pending'")).scalar_one()
    if held:
        raise RuntimeError(f"Approve or reject the {held} held commission(s) before downgrading")
    op.execute("DELETE FROM settings WHERE key IN ('referral.currency', 'referral.review_above_value')")
    op.drop_column("attribution_decisions", "currency")
    op.execute("UPDATE attribution_decisions SET outcome = 'accepted' WHERE outcome = 'held'")
    _replace_check(
        "ck_attribution_decisions_outcome", "attribution_decisions", "outcome IN ('accepted', 'duplicate', 'rejected')"
    )
    op.execute("UPDATE commissions SET status = 'reversed' WHERE status = 'rejected'")
    _replace_check("ck_commissions_status", "commissions", "status IN ('pending', 'approved', 'paid', 'reversed')")
