"""Runbooks in more than one language: 01-deploy.he.md next to 01-deploy.md is its Hebrew, kept with it.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-27 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("runbooks", "runbook_revisions"):
        op.add_column(table, sa.Column("translations", JSONB(), server_default="{}", nullable=False))


def downgrade() -> None:
    for table in ("runbook_revisions", "runbooks"):
        op.drop_column(table, "translations")
