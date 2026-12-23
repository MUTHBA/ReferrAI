"""seed referral.merchant_hosts: shop websites that receive the click ID

Revision ID: b2d5e7f9a1c3
Revises: a1c4d6e8f0b2
Create Date: 2026-12-24 04:00:00.000000

Starts empty, so redirects do not change until an admin adds a website.
"""

import uuid
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b2d5e7f9a1c3"
down_revision: Union[str, None] = "a1c4d6e8f0b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_settings = sa.table(
    "settings",
    sa.column("id", postgresql.UUID(as_uuid=True)),
    sa.column("key", sa.String),
    sa.column("value", postgresql.JSONB),
    sa.column("description", sa.Text),
)


def upgrade() -> None:
    exists = op.get_bind().execute(sa.text("SELECT 1 FROM settings WHERE key = 'referral.merchant_hosts'")).first()
    if not exists:
        op.bulk_insert(
            _settings,
            [
                {
                    "id": uuid.uuid4(),
                    "key": "referral.merchant_hosts",
                    "value": [],
                    "description": "Shop websites that receive the click ID when a visitor follows a referral link (exact names).",
                }
            ],
        )


def downgrade() -> None:
    op.execute("DELETE FROM settings WHERE key = 'referral.merchant_hosts'")
