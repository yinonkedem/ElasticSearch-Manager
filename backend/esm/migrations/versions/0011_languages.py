"""Hebrew and English: each user's language and theme, and stored sentences kept as messages.

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-18 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    op.add_column("users", sa.Column("language", sa.String(length=8), nullable=True))
    op.add_column("users", sa.Column("theme", sa.String(length=8), nullable=True))
    op.add_column("change_events", sa.Column("summary_msg", JSON, nullable=True))
    op.add_column("findings", sa.Column("texts", JSON, nullable=True))


def downgrade() -> None:
    op.drop_column("findings", "texts")
    op.drop_column("change_events", "summary_msg")
    op.drop_column("users", "theme")
    op.drop_column("users", "language")
