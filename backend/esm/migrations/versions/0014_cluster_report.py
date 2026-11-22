"""The cluster report: ownership rules for a whole system (by the naming rule), and scans asked for from it.

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-22 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WHEN = sa.DateTime(timezone=True)


def upgrade() -> None:
    # pattern: an index name pattern (orders-*); system: every index whose first word is the pattern
    op.add_column(
        "ownership_rules", sa.Column("kind", sa.String(length=16), server_default="pattern", nullable=False)
    )
    op.create_table(
        "cluster_scans",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("cluster_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="requested", nullable=False),
        sa.Column("requested_by", sa.String(length=128), nullable=True),
        sa.Column("requested_at", WHEN, server_default=sa.text("now()"), nullable=False),
        sa.Column("started_at", WHEN, nullable=True),
        sa.Column("finished_at", WHEN, nullable=True),
        sa.Column("jobs", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["cluster_id"], ["clusters.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_cluster_scans_cluster_id", "cluster_scans", ["cluster_id"])
    # One open scan per cluster: asking again while one runs gives the running one.
    op.create_index(
        "uq_cluster_scans_open",
        "cluster_scans",
        ["cluster_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('requested', 'running')"),
    )


def downgrade() -> None:
    op.drop_index("uq_cluster_scans_open", table_name="cluster_scans")
    op.drop_index("ix_cluster_scans_cluster_id", table_name="cluster_scans")
    op.drop_table("cluster_scans")
    op.drop_column("ownership_rules", "kind")
