"""Guides and runbooks (with their versions and pictures), and automations with their runs.

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-19 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = postgresql.JSONB(astext_type=sa.Text())
WHEN = sa.DateTime(timezone=True)
TAGS = postgresql.ARRAY(sa.String(length=40))


def upgrade() -> None:
    op.create_table(
        "guides",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=True),
        sa.Column("body", sa.Text(), server_default="", nullable=False),
        sa.Column("audience", sa.String(length=16), server_default="everyone", nullable=False),
        sa.Column("category", sa.String(length=80), nullable=True),
        sa.Column("tags", TAGS, server_default="{}", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_at", WHEN, server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=True),
        sa.Column("updated_at", WHEN, nullable=True),
        sa.Column("updated_by", sa.String(length=128), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_index("ix_guides_category", "guides", ["category"])
    op.create_table(
        "guide_revisions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("guide_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("summary", sa.String(length=500), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("audience", sa.String(length=16), nullable=False),
        sa.Column("category", sa.String(length=80), nullable=True),
        sa.Column("tags", TAGS, server_default="{}", nullable=False),
        sa.Column("saved_at", WHEN, server_default=sa.text("now()"), nullable=False),
        sa.Column("saved_by", sa.String(length=128), nullable=True),
        sa.ForeignKeyConstraint(["guide_id"], ["guides.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("guide_id", "version"),
    )
    op.create_index("ix_guide_revisions_guide_id", "guide_revisions", ["guide_id"])
    op.create_table(
        "guide_images",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("guide_id", sa.Integer(), nullable=True),
        sa.Column("filename", sa.String(length=200), nullable=False),
        sa.Column("content_type", sa.String(length=40), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", WHEN, server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=True),
        sa.ForeignKeyConstraint(["guide_id"], ["guides.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_guide_images_guide_id", "guide_images", ["guide_id"])
    op.create_table(
        "automations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("fields", JSON, server_default="[]", nullable=False),
        sa.Column("steps", JSON, server_default="[]", nullable=False),
        sa.Column("created_at", WHEN, server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=True),
        sa.Column("updated_at", WHEN, nullable=True),
        sa.Column("updated_by", sa.String(length=128), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_table(
        "automation_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("automation", sa.String(length=120), nullable=False),
        sa.Column("automation_name", sa.String(length=200), nullable=False),
        sa.Column("cluster_id", sa.Integer(), nullable=True),
        sa.Column("cluster_name", sa.String(length=200), nullable=False),
        sa.Column("values", JSON, server_default="{}", nullable=False),
        sa.Column("steps", JSON, server_default="[]", nullable=False),
        sa.Column("dry_run", JSON, nullable=True),
        sa.Column("results", JSON, nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("account", sa.String(length=256), nullable=True),
        sa.Column("run_by", sa.String(length=128), nullable=True),
        sa.Column("run_at", WHEN, server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["cluster_id"], ["clusters.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_automation_runs_automation", "automation_runs", ["automation"])


def downgrade() -> None:
    op.drop_table("automation_runs")
    op.drop_table("automations")
    op.drop_table("guide_images")
    op.drop_table("guide_revisions")
    op.drop_table("guides")
