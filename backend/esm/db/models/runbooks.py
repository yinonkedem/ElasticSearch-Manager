"""The DBA team's runbooks, scripts and templates, imported from a .zip of their git repository, and the
values filled in for the runbooks' variables (one set per portal, so per environment). Imports never
delete: what left the repository is kept as removed, with its versions."""

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from esm.db.base import Base, created_at_column


class Runbook(Base):
    __tablename__ = "runbooks"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True)
    path: Mapped[str] = mapped_column(String(500), unique=True)  # in the repository
    title: Mapped[str] = mapped_column(String(200))
    topic: Mapped[str] = mapped_column(String(80), index=True)
    platform: Mapped[str] = mapped_column(String(16))  # kubernetes | vms | any
    kind: Mapped[str] = mapped_column(String(16))  # runbook | explainer | reference
    order: Mapped[int | None] = mapped_column(Integer)
    body: Mapped[str] = mapped_column(Text)  # Markdown, without the header and the title
    # In other languages (01-deploy.he.md next to 01-deploy.md): {"he": {"title", "body", "topic"?}}
    translations: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    sha256: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    removed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = created_at_column()
    imported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    imported_by: Mapped[str | None] = mapped_column(String(128))


class RunbookFile(Base):
    """A script, template or settings file from the runbooks' folders, as text."""

    __tablename__ = "runbook_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    path: Mapped[str] = mapped_column(String(500), unique=True)
    kind: Mapped[str] = mapped_column(String(16))  # script | template | env | config
    language: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    removed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = created_at_column()
    imported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    imported_by: Mapped[str | None] = mapped_column(String(128))


class RunbookRevision(Base):
    """Every imported version of a runbook or file."""

    __tablename__ = "runbook_revisions"

    id: Mapped[int] = mapped_column(primary_key=True)
    runbook_id: Mapped[int | None] = mapped_column(ForeignKey("runbooks.id", ondelete="CASCADE"), index=True)
    file_id: Mapped[int | None] = mapped_column(
        ForeignKey("runbook_files.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text)
    translations: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    saved_at: Mapped[datetime] = created_at_column()
    saved_by: Mapped[str | None] = mapped_column(String(128))


class RunbookValue(Base):
    """A value filled in for a runbook variable (HARBOR, CLUSTER ...); passwords are never kept."""

    __tablename__ = "runbook_values"

    name: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(1000))
    updated_at: Mapped[datetime] = created_at_column()
    updated_by: Mapped[str | None] = mapped_column(String(128))
