"""Advisor findings.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-18 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = postgresql.JSONB(astext_type=sa.Text())
WHEN = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "findings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("rule", sa.String(length=64), nullable=False),
        sa.Column("category", sa.String(length=16), nullable=False),
        sa.Column("cluster_id", sa.Integer(), nullable=True),
        sa.Column("object_kind", sa.String(length=32), nullable=False),
        sa.Column("object_key", sa.String(length=400), nullable=False),
        sa.Column("family_key", sa.String(length=400), nullable=True),
        sa.Column("project_id", sa.Integer(), nullable=True),
        sa.Column("severity", sa.String(length=16), nullable=False),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("evidence", JSON, server_default="{}", nullable=False),
        sa.Column("fix", sa.Text(), nullable=True),
        sa.Column("fix_note", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="open", nullable=False),
        sa.Column("first_seen_at", WHEN, server_default=sa.text("now()"), nullable=False),
        sa.Column("last_seen_at", WHEN, nullable=False),
        sa.Column("resolved_at", WHEN, nullable=True),
        sa.Column("reopened", sa.Integer(), server_default="0", nullable=False),
        sa.Column("status_by", sa.String(length=128), nullable=True),
        sa.Column("status_at", WHEN, nullable=True),
        sa.Column("status_note", sa.Text(), nullable=True),
        sa.Column("suppressed_until", WHEN, nullable=True),
        sa.Column("notified_at", WHEN, nullable=True),
        sa.ForeignKeyConstraint(["cluster_id"], ["clusters.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("fingerprint"),
    )
    op.create_index("ix_findings_rule", "findings", ["rule"])
    op.create_index("ix_findings_cluster_id", "findings", ["cluster_id"])
    op.create_index("ix_findings_project_id", "findings", ["project_id"])
    op.create_index("ix_findings_status", "findings", ["status"])


def downgrade() -> None:
    for name in ("status", "project_id", "cluster_id", "rule"):
        op.drop_index(f"ix_findings_{name}", table_name="findings")
    op.drop_table("findings")
