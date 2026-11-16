"""Sign-in with Active Directory: each project's directory groups, and where a membership came from.

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-16 19:10:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column(
            "directory_groups", postgresql.ARRAY(sa.String(length=512)), server_default="{}", nullable=False
        ),
    )
    op.add_column(
        "project_members", sa.Column("source", sa.String(length=16), server_default="manual", nullable=False)
    )


def downgrade() -> None:
    op.drop_column("project_members", "source")
    op.drop_column("projects", "directory_groups")
