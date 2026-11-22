"""Change and retire requests, retired projects, and the Word files guides were made from.

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-22 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WHEN = sa.DateTime(timezone=True)


def upgrade() -> None:
    # new: a new project or new data; change: changes the setup of a project; retire: the project stops
    op.add_column("requests", sa.Column("kind", sa.String(length=16), server_default="new", nullable=False))
    op.add_column("requests", sa.Column("base_request_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "requests_base_request_id_fkey",
        "requests",
        "requests",
        ["base_request_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("projects", sa.Column("retired_at", WHEN, nullable=True))
    op.add_column("projects", sa.Column("retired_by", sa.String(length=128), nullable=True))
    op.create_table(
        "guide_files",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("guide_id", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(length=200), nullable=False),
        sa.Column("content_type", sa.String(length=120), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", WHEN, server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=True),
        sa.ForeignKeyConstraint(["guide_id"], ["guides.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_guide_files_guide_id", "guide_files", ["guide_id"])


def downgrade() -> None:
    op.drop_index("ix_guide_files_guide_id", table_name="guide_files")
    op.drop_table("guide_files")
    op.drop_column("projects", "retired_by")
    op.drop_column("projects", "retired_at")
    op.drop_constraint("requests_base_request_id_fkey", "requests", type_="foreignkey")
    op.drop_column("requests", "base_request_id")
    op.drop_column("requests", "kind")
