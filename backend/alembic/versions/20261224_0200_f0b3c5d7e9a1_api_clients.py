"""api_clients: API keys for the merchant's server

Revision ID: f0b3c5d7e9a1
Revises: e9a2b4c6d8f0
Create Date: 2026-12-24 02:00:00.000000

Also adds attribution_decisions.api_client_id: which key submitted a sale.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "f0b3c5d7e9a1"
down_revision: Union[str, None] = "e9a2b4c6d8f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_UUID = postgresql.UUID(as_uuid=True)
_FK = "fk_attribution_decisions_api_client_id"


def upgrade() -> None:
    op.create_table(
        "api_clients",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("key_prefix", sa.String(16), nullable=False, unique=True),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("created_by", _UUID, sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("attribution_decisions", sa.Column("api_client_id", _UUID, nullable=True))
    op.create_foreign_key(_FK, "attribution_decisions", "api_clients", ["api_client_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint(_FK, "attribution_decisions", type_="foreignkey")
    op.drop_column("attribution_decisions", "api_client_id")
    op.drop_table("api_clients")
