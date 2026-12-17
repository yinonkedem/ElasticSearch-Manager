from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from esm.db.base import Base, created_at_column


class Environment(Base):
    """A deployment stage such as prod, test or dev. Rows, not code: add more environments any time."""

    __tablename__ = "environments"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(64))
    is_production: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    sort_order: Mapped[int] = mapped_column(Integer, default=100, server_default="100")
    created_at: Mapped[datetime] = created_at_column()


class Collector(Base):
    """Who polls a cluster. Today always this portal's own worker ("central"): one portal per environment."""

    __tablename__ = "collectors"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(16))  # central | agent
    zone: Mapped[str | None] = mapped_column(String(64))
    token_hash: Mapped[str | None] = mapped_column(String(128))
    version: Mapped[str | None] = mapped_column(String(32))
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_column()


class Cluster(Base):
    __tablename__ = "clusters"

    id: Mapped[int] = mapped_column(primary_key=True)
    environment_id: Mapped[int] = mapped_column(
        ForeignKey("environments.id", ondelete="RESTRICT"), index=True
    )
    collector_id: Mapped[int] = mapped_column(ForeignKey("collectors.id", ondelete="RESTRICT"), index=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    hosts: Mapped[list[str]] = mapped_column(ARRAY(String(512)))
    kibana_url: Mapped[str | None] = mapped_column(String(512))
    auth_type: Mapped[str] = mapped_column(String(16), default="basic", server_default="basic")
    # Encrypted with the master key (ESM_MASTER_KEYS); never returned by the API.
    credentials_enc: Mapped[str | None] = mapped_column(Text)
    # Optional account that may read documents, for the sample viewer only (never used to collect).
    sample_credentials_enc: Mapped[str | None] = mapped_column(Text)
    ca_pem: Mapped[str | None] = mapped_column(Text)
    tls_mode: Mapped[str] = mapped_column(String(16), default="strict", server_default="strict")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")

    # Filled in by collection.
    cluster_uuid: Mapped[str | None] = mapped_column(String(64), index=True)
    es_cluster_name: Mapped[str | None] = mapped_column(String(256))
    version: Mapped[str | None] = mapped_column(String(32))
    license_type: Mapped[str | None] = mapped_column(String(32))
    license_status: Mapped[str | None] = mapped_column(String(32))
    license_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    health: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="pending", server_default="pending")
    status_message: Mapped[str | None] = mapped_column(Text)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    capabilities: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")

    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    environment: Mapped[Environment] = relationship(lazy="joined")
    collector: Mapped[Collector] = relationship(lazy="joined")


class ClusterState(Base):
    """Latest summary of a cluster (health, nodes, indices), kept small for the fleet overview."""

    __tablename__ = "cluster_state"

    cluster_id: Mapped[int] = mapped_column(ForeignKey("clusters.id", ondelete="CASCADE"), primary_key=True)
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # Object kinds whose first full inventory is done: later differences become change events.
    baselines: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    jobs: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ClusterScan(Base):
    """One cluster read now (a scan button): the worker runs the jobs asked for, one after another."""

    __tablename__ = "cluster_scans"
    __table_args__ = (
        Index(
            "uq_cluster_scans_open",
            "cluster_id",
            unique=True,
            postgresql_where=text("status IN ('requested', 'running')"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    cluster_id: Mapped[int] = mapped_column(ForeignKey("clusters.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="requested", server_default="requested")
    requested_by: Mapped[str | None] = mapped_column(String(128))
    # Which scan buttons (esm.collect.scheduler.SCANS); empty: everything but field usage and the audit logs.
    kinds: Mapped[list[str]] = mapped_column(ARRAY(String(16)), default=list, server_default="{}")
    requested_at: Mapped[datetime] = created_at_column()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    jobs: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")  # job: {ok, error}
    error: Mapped[str | None] = mapped_column(Text)


class ChangeEvent(Base):
    """One change in one cluster: index created, mapping changed, template updated, node left..."""

    __tablename__ = "change_events"
    # The timeline is filtered by who made a change.
    __table_args__ = (Index("ix_change_events_actor_user", text("(actor ->> 'user')")),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    cluster_id: Mapped[int] = mapped_column(ForeignKey("clusters.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(64), index=True)
    object_kind: Mapped[str] = mapped_column(String(32))
    object_name: Mapped[str] = mapped_column(String(400))
    family_key: Mapped[str | None] = mapped_column(String(400))
    severity: Mapped[str] = mapped_column(String(16), default="info", server_default="info")
    summary: Mapped[str] = mapped_column(Text)  # in English
    # The summary as a message, rendered in the reader's language (esm.i18n); None on events from before 1.1.
    summary_msg: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # The previous successful collection of what changed: the change happened after it (and before ts).
    since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Who did it, from the security audit logs (esm.audit.correlate): {"status": "found", "user": ...}.
    actor: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
