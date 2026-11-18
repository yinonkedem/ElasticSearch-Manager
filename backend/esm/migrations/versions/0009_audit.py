"""Who did what: audit log sources, principals seen in them, and principals assigned to projects.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-17 13:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = postgresql.JSONB(astext_type=sa.Text())
NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "audit_sources",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("cluster_id", sa.Integer(), nullable=False),
        sa.Column("pattern", sa.String(length=300), nullable=False),
        sa.Column("profile", sa.String(length=8), server_default="auto", nullable=False),
        sa.Column("detected_profile", sa.String(length=8), nullable=True),
        sa.Column("enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("cursor_ms", sa.BigInteger(), nullable=False),
        sa.Column("pending_upper_ms", sa.BigInteger(), nullable=True),
        sa.Column("started_ms", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="waiting", nullable=False),
        sa.Column("status_message", sa.Text(), nullable=True),
        sa.Column("stats", JSON, server_default="{}", nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_event_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["cluster_id"], ["clusters.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_audit_sources_cluster_id", "audit_sources", ["cluster_id"])
    op.create_table(
        "audit_principals",
        sa.Column("cluster_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=300), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("realm", sa.String(length=128), nullable=True),
        sa.Column("owner", sa.String(length=300), nullable=True),
        sa.Column("roles", postgresql.ARRAY(sa.String(length=256)), server_default="{}", nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_ip", sa.String(length=64), nullable=True),
        sa.Column("last_denied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["cluster_id"], ["clusters.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("cluster_id", "key"),
    )
    op.create_index("ix_audit_principals_last_seen_at", "audit_principals", ["last_seen_at"])
    op.create_table(
        "principal_projects",
        sa.Column("key", sa.String(length=300), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("assigned_by", sa.String(length=128), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("key"),
    )
    op.create_index("ix_principal_projects_project_id", "principal_projects", ["project_id"])
    # When the change was not there yet (the previous collection), and who made it.
    op.add_column("change_events", sa.Column("since", sa.DateTime(timezone=True), nullable=True))
    op.execute("CREATE INDEX ix_change_events_actor_user ON change_events ((actor ->> 'user'))")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_change_events_actor_user")
    op.drop_column("change_events", "since")
    op.drop_index("ix_principal_projects_project_id", table_name="principal_projects")
    op.drop_table("principal_projects")
    op.drop_index("ix_audit_principals_last_seen_at", table_name="audit_principals")
    op.drop_table("audit_principals")
    op.drop_index("ix_audit_sources_cluster_id", table_name="audit_sources")
    op.drop_table("audit_sources")
