"""Scans by kind: each scan button reads one part of a cluster (health, nodes, indices...), so a scan records
which parts were asked for. Empty: everything (the scans from before).

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-17 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "cluster_scans",
        sa.Column("kinds", postgresql.ARRAY(sa.String(length=16)), server_default="{}", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("cluster_scans", "kinds")
