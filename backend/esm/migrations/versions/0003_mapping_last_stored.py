"""Mapping blobs remember when an index last stored them, so housekeeping can remove unused ones.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-16 09:12:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("mapping_blobs", "created_at", new_column_name="last_stored_at")


def downgrade() -> None:
    op.alter_column("mapping_blobs", "last_stored_at", new_column_name="created_at")
