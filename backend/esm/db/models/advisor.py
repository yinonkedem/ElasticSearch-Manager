"""Advisor findings: a problem one rule sees in one cluster object, kept from first to last sight."""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from esm.db.base import Base, created_at_column


class AdvisorFinding(Base):
    """open → (acknowledged | suppressed) → resolved when the rule no longer sees it; it reopens if it
    comes back. Suppressed findings may come back open after a date."""

    __tablename__ = "findings"

    id: Mapped[int] = mapped_column(primary_key=True)
    # rule + cluster + object: the same problem is one row, however often it is seen.
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)
    rule: Mapped[str] = mapped_column(String(64), index=True)
    category: Mapped[str] = mapped_column(String(16))
    cluster_id: Mapped[int | None] = mapped_column(ForeignKey("clusters.id", ondelete="CASCADE"), index=True)
    object_kind: Mapped[str] = mapped_column(String(32))
    object_key: Mapped[str] = mapped_column(String(400))
    family_key: Mapped[str | None] = mapped_column(String(400))
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), index=True)
    severity: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(500))
    detail: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    fix: Mapped[str | None] = mapped_column(Text)
    fix_note: Mapped[str | None] = mapped_column(Text)
    # title, detail, fix and fix_note as messages, rendered in the reader's language (the columns above hold
    # the English, for notifications and findings from before 1.1).
    texts: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16), default="open", server_default="open", index=True)
    first_seen_at: Mapped[datetime] = created_at_column()
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reopened: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Who acknowledged or suppressed it, when, why, and (suppressed) until when.
    status_by: Mapped[str | None] = mapped_column(String(128))
    status_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_note: Mapped[str | None] = mapped_column(Text)
    suppressed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
