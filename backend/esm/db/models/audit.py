"""Who did what: where each environment's security audit logs are, and the principals found in them.

The counts and the events themselves live in the telemetry store (esm-audit-activity, esm-audit-events).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from esm.db.base import Base, created_at_column


class AuditSource(Base):
    """An audit data stream on one of the registered clusters. It may hold the audit events of several
    clusters (one Filebeat per zone): each event is matched to its cluster by cluster.uuid."""

    __tablename__ = "audit_sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    cluster_id: Mapped[int] = mapped_column(ForeignKey("clusters.id", ondelete="CASCADE"), index=True)
    pattern: Mapped[str] = mapped_column(String(300))
    profile: Mapped[str] = mapped_column(String(8), default="auto", server_default="auto")  # auto | raw | ecs
    detected_profile: Mapped[str | None] = mapped_column(String(8))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # The next window starts here (epoch ms of the tail field). Everything before it has been read once.
    cursor_ms: Mapped[int] = mapped_column(BigInteger)
    # Set while a window is being read: a retry reads exactly the same window, so nothing is counted twice.
    pending_upper_ms: Mapped[int | None] = mapped_column(BigInteger)
    started_ms: Mapped[int] = mapped_column(BigInteger)  # where reading began (history before it is not read)
    status: Mapped[str] = mapped_column(String(16), default="waiting", server_default="waiting")
    status_message: Mapped[str | None] = mapped_column(Text)
    # Last window: events read, requests, kept, counts, clusters found by uuid, lag...
    stats: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), onupdate=func.now())


class AuditPrincipal(Base):
    """A user or API key seen in a cluster's audit log: when last, from where, with which roles."""

    __tablename__ = "audit_principals"

    cluster_id: Mapped[int] = mapped_column(ForeignKey("clusters.id", ondelete="CASCADE"), primary_key=True)
    key: Mapped[str] = mapped_column(String(300), primary_key=True)  # user:<name> | apikey:<id> | anonymous
    type: Mapped[str] = mapped_column(String(16))  # user | api_key | service | anonymous
    name: Mapped[str] = mapped_column(String(300))
    realm: Mapped[str | None] = mapped_column(String(128))
    owner: Mapped[str | None] = mapped_column(String(300))  # an API key's owner
    roles: Mapped[list[str]] = mapped_column(ARRAY(String(256)), default=list, server_default="{}")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    last_ip: Mapped[str | None] = mapped_column(String(64))
    last_denied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PrincipalProject(Base):
    """An admin's decision that a principal (an application's user or API key) belongs to a project."""

    __tablename__ = "principal_projects"

    key: Mapped[str] = mapped_column(String(300), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    assigned_by: Mapped[str | None] = mapped_column(String(128))
    assigned_at: Mapped[datetime] = created_at_column()
