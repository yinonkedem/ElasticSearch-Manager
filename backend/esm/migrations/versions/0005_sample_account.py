"""An optional account per cluster that may read documents, used only by the sample document viewer.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-16 14:05:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("clusters", sa.Column("sample_credentials_enc", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("clusters", "sample_credentials_enc")
