"""Projects, their members, ownership rules and assignments; who owns each index pattern.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-16 16:30:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("team", sa.String(length=128), nullable=True),
        sa.Column("criticality", sa.String(length=16), server_default="medium", nullable=False),
        sa.Column("classification", sa.String(length=16), server_default="internal", nullable=False),
        sa.Column("contacts", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("aliases", postgresql.ARRAY(sa.String(length=64)), server_default="{}", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_table(
        "project_members",
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=16), server_default="member", nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("project_id", "user_id"),
    )
    op.create_table(
        "ownership_rules",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("pattern", sa.String(length=400), nullable=False),
        sa.Column("cluster_id", sa.Integer(), nullable=True),
        sa.Column("priority", sa.Integer(), server_default="100", nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["cluster_id"], ["clusters.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ownership_rules_project_id", "ownership_rules", ["project_id"])
    op.create_table(
        "family_assignments",
        sa.Column("cluster_id", sa.Integer(), nullable=False),
        sa.Column("family_key", sa.String(length=400), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("assigned_by", sa.String(length=128), nullable=True),
        sa.Column("assigned_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["cluster_id"], ["clusters.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("cluster_id", "family_key"),
    )
    op.create_index("ix_family_assignments_project_id", "family_assignments", ["project_id"])
    op.add_column("es_indices", sa.Column("meta_project", sa.String(length=128), nullable=True))
    # Indices collected before this version: take the project from their stored mapping's _meta.
    op.execute(
        """
        UPDATE es_indices AS i
        SET meta_project = left(coalesce(
            nullif(trim(b.body -> '_meta' ->> 'project'), ''), nullif(trim(b.body -> '_meta' ->> 'team'), '')
        ), 128)
        FROM mapping_blobs AS b
        WHERE b.hash = i.mapping_hash AND jsonb_typeof(b.body -> '_meta') = 'object'
        """
    )
    op.add_column("es_families", sa.Column("meta_project", sa.String(length=128), nullable=True))
    op.add_column("es_families", sa.Column("meta_source", sa.String(length=32), nullable=True))
    op.add_column("es_families", sa.Column("project_id", sa.Integer(), nullable=True))
    op.add_column("es_families", sa.Column("owner_source", sa.String(length=16), nullable=True))
    op.add_column("es_families", sa.Column("owner_detail", sa.String(length=400), nullable=True))
    op.create_foreign_key(
        "fk_es_families_project_id", "es_families", "projects", ["project_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index("ix_es_families_project_id", "es_families", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_es_families_project_id", table_name="es_families")
    op.drop_constraint("fk_es_families_project_id", "es_families", type_="foreignkey")
    for column in ("owner_detail", "owner_source", "project_id", "meta_source", "meta_project"):
        op.drop_column("es_families", column)
    op.drop_column("es_indices", "meta_project")
    op.drop_table("family_assignments")
    op.drop_table("ownership_rules")
    op.drop_table("project_members")
    op.drop_table("projects")
