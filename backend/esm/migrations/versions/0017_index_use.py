"""Unused indices and force-merge candidates: since when an index has had no searches and no writes (as far as
the scans saw), and how many segments its primary shards have.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-20 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("es_indices", sa.Column("no_search_since", sa.DateTime(timezone=True), nullable=True))
    op.add_column("es_indices", sa.Column("no_write_since", sa.DateTime(timezone=True), nullable=True))
    op.add_column("es_indices", sa.Column("pri_segments", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("es_indices", "pri_segments")
    op.drop_column("es_indices", "no_write_since")
    op.drop_column("es_indices", "no_search_since")
