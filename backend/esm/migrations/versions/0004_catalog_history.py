"""Data catalog deep dive: mapping history per family, template drift, field usage, disk usage reports.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-16 12:20:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("es_families", sa.Column("fields_limit", sa.Integer(), nullable=True))
    op.add_column("es_families", sa.Column("drift", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column(
        "es_families", sa.Column("field_usage", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    op.add_column("es_families", sa.Column("field_usage_since", sa.DateTime(timezone=True), nullable=True))
    op.add_column("es_families", sa.Column("field_usage_at", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "family_mapping_versions",
        sa.Column("cluster_id", sa.Integer(), nullable=False),
        sa.Column("family_key", sa.String(length=400), nullable=False),
        sa.Column("hash", sa.String(length=64), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_index", sa.String(length=300), nullable=False),
        sa.Column("first_index_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["cluster_id"], ["clusters.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("cluster_id", "family_key", "hash"),
    )
    op.create_table(
        "disk_usage_reports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("cluster_id", sa.Integer(), nullable=False),
        sa.Column("family_key", sa.String(length=400), nullable=True),
        sa.Column("index_name", sa.String(length=300), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("requested_by", sa.String(length=128), nullable=True),
        sa.Column(
            "requested_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["cluster_id"], ["clusters.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_disk_usage_reports_cluster_id", "disk_usage_reports", ["cluster_id"])


def downgrade() -> None:
    op.drop_index("ix_disk_usage_reports_cluster_id", table_name="disk_usage_reports")
    op.drop_table("disk_usage_reports")
    op.drop_table("family_mapping_versions")
    for column in ("field_usage_at", "field_usage_since", "field_usage", "drift", "fields_limit"):
        op.drop_column("es_families", column)
