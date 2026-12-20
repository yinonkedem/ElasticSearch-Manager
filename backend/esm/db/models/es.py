"""Current state of every cluster's contents, upserted by collection. Rows are soft-deleted (deleted_at)."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from esm.db.base import Base, created_at_column

CLUSTER_FK = "clusters.id"


class EsNode(Base):
    __tablename__ = "es_nodes"

    cluster_id: Mapped[int] = mapped_column(ForeignKey(CLUSTER_FK, ondelete="CASCADE"), primary_key=True)
    node_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(256))
    host: Mapped[str | None] = mapped_column(String(256))
    ip: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[str | None] = mapped_column(String(32))
    roles: Mapped[list[str]] = mapped_column(ARRAY(String(32)), default=list, server_default="{}")
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    os: Mapped[str | None] = mapped_column(String(128))
    jvm_version: Mapped[str | None] = mapped_column(String(64))
    cpu_count: Mapped[int | None] = mapped_column(Integer)
    heap_max_bytes: Mapped[int | None] = mapped_column(BigInteger)
    # Latest load: heap/cpu/disk percentages, shard count, thread-pool rejections...
    stats: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    first_seen_at: Mapped[datetime] = created_at_column()
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EsIndex(Base):
    __tablename__ = "es_indices"
    __table_args__ = (
        Index("ix_es_indices_cluster_name", "cluster_id", "name"),
        Index("ix_es_indices_cluster_family", "cluster_id", "family_key"),
    )

    cluster_id: Mapped[int] = mapped_column(ForeignKey(CLUSTER_FK, ondelete="CASCADE"), primary_key=True)
    uuid: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    data_stream: Mapped[str | None] = mapped_column(String(300))
    family_key: Mapped[str | None] = mapped_column(String(400))
    health: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str | None] = mapped_column(String(16))  # open | close
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    system: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    primaries: Mapped[int | None] = mapped_column(Integer)
    replicas: Mapped[int | None] = mapped_column(Integer)
    # Lucene document count: includes hidden nested documents.
    docs_count: Mapped[int | None] = mapped_column(BigInteger)
    docs_deleted: Mapped[int | None] = mapped_column(BigInteger)
    # Top-level documents, counted separately only for indices with nested fields.
    top_level_docs: Mapped[int | None] = mapped_column(BigInteger)
    store_bytes: Mapped[int | None] = mapped_column(BigInteger)
    pri_store_bytes: Mapped[int | None] = mapped_column(BigInteger)
    created_at_es: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    index_mode: Mapped[str | None] = mapped_column(String(16))
    content: Mapped[str | None] = mapped_column(String(16))
    ds_type: Mapped[str | None] = mapped_column(String(16))
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    aliases: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default="[]")
    lifecycle: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # ILM or data stream lifecycle state
    lifecycle_error: Mapped[str | None] = mapped_column(String(1000))
    mapping_hash: Mapped[str | None] = mapped_column(String(64))
    field_count: Mapped[int | None] = mapped_column(Integer)
    fields_limit: Mapped[int | None] = mapped_column(Integer)
    has_nested: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # The project its mapping's _meta names (e.g. {"_meta": {"project": "payments"}}), if any.
    meta_project: Mapped[str | None] = mapped_column(String(128))
    mapping_version: Mapped[int | None] = mapped_column(BigInteger)
    settings_version: Mapped[int | None] = mapped_column(BigInteger)
    aliases_version: Mapped[int | None] = mapped_column(BigInteger)
    # Previous counters, to turn totals into rates.
    counters: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    indexing_rate: Mapped[float | None] = mapped_column(Float)
    search_rate: Mapped[float | None] = mapped_column(Float)
    query_latency_ms: Mapped[float | None] = mapped_column(Float)
    # Since when the scans saw no search (no write) on it: its counters did not grow. None: not known yet.
    no_search_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    no_write_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pri_segments: Mapped[int | None] = mapped_column(Integer)  # segments of its primary shards, together
    first_seen_at: Mapped[datetime] = created_at_column()
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EsDataStream(Base):
    __tablename__ = "es_data_streams"

    cluster_id: Mapped[int] = mapped_column(ForeignKey(CLUSTER_FK, ondelete="CASCADE"), primary_key=True)
    name: Mapped[str] = mapped_column(String(300), primary_key=True)
    ds_type: Mapped[str | None] = mapped_column(String(16))
    dataset: Mapped[str | None] = mapped_column(String(200))
    namespace: Mapped[str | None] = mapped_column(String(100))
    template: Mapped[str | None] = mapped_column(String(300))
    ilm_policy: Mapped[str | None] = mapped_column(String(300))
    lifecycle: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    managed_by: Mapped[str | None] = mapped_column(String(64))
    index_mode: Mapped[str | None] = mapped_column(String(16))
    generation: Mapped[int | None] = mapped_column(Integer)
    backing_count: Mapped[int | None] = mapped_column(Integer)
    write_index: Mapped[str | None] = mapped_column(String(300))
    health: Mapped[str | None] = mapped_column(String(16))
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    system: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    store_bytes: Mapped[int | None] = mapped_column(BigInteger)
    max_timestamp: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    first_seen_at: Mapped[datetime] = created_at_column()
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EsFamily(Base):
    """An index pattern as people think of it (data stream, rollover alias, daily indices...), with totals."""

    __tablename__ = "es_families"
    __table_args__ = (UniqueConstraint("cluster_id", "key", name="uq_es_families_cluster_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    cluster_id: Mapped[int] = mapped_column(ForeignKey(CLUSTER_FK, ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(400))
    name: Mapped[str] = mapped_column(String(400))
    kind: Mapped[str] = mapped_column(String(16))
    pattern: Mapped[str] = mapped_column(String(400))
    template: Mapped[str | None] = mapped_column(String(300))
    index_count: Mapped[int] = mapped_column(Integer, default=0)
    docs_count: Mapped[int] = mapped_column(BigInteger, default=0)
    store_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    pri_store_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    shards: Mapped[int] = mapped_column(Integer, default=0)
    index_mode: Mapped[str | None] = mapped_column(String(16))
    content: Mapped[str | None] = mapped_column(String(16))
    ds_type: Mapped[str | None] = mapped_column(String(16))
    newest_index: Mapped[str | None] = mapped_column(String(300))
    oldest_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    newest_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lifecycle_policy: Mapped[str | None] = mapped_column(String(300))
    lifecycle_errors: Mapped[int] = mapped_column(Integer, default=0)
    mapping_variants: Mapped[int] = mapped_column(Integer, default=0)
    # Field count and limit of the member closest to its index.mapping.total_fields.limit.
    max_field_count: Mapped[int | None] = mapped_column(Integer)
    fields_limit: Mapped[int | None] = mapped_column(Integer)
    type_conflicts: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    # Newest index versus its template: how many fields came from where (templates.Comparison.summary).
    drift: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Searches per field since the shards started tracking (newest indices), from _field_usage_stats.
    field_usage: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    field_usage_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    field_usage_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    indexing_rate: Mapped[float | None] = mapped_column(Float)
    search_rate: Mapped[float | None] = mapped_column(Float)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # The project its _meta names (newest index mapping, data stream or template) and where that was found.
    meta_project: Mapped[str | None] = mapped_column(String(128))
    meta_source: Mapped[str | None] = mapped_column(String(32))
    # Its owner: assigned by an admin, from _meta, or from an ownership rule (ownership.assign_owners).
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="SET NULL"), index=True)
    owner_source: Mapped[str | None] = mapped_column(String(16))  # assigned | meta | rule
    owner_detail: Mapped[str | None] = mapped_column(String(400))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EsObject(Base):
    """Configuration objects: templates, lifecycle and snapshot policies, pipelines, users, roles, keys."""

    __tablename__ = "es_objects"

    cluster_id: Mapped[int] = mapped_column(ForeignKey(CLUSTER_FK, ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(300), primary_key=True)
    hash: Mapped[str] = mapped_column(String(64))
    body: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # Changing details that are not part of the definition (last run, expiry, usage counts...).
    info: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    managed_by_esm: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    builtin: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    first_seen_at: Mapped[datetime] = created_at_column()
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MappingBlob(Base):
    """Each distinct mapping, stored once (daily indices of a family usually share one)."""

    __tablename__ = "mapping_blobs"

    hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    body: Mapped[dict[str, Any]] = mapped_column(JSONB)
    field_count: Mapped[int] = mapped_column(Integer)
    # When an index last stored this mapping. Housekeeping removes mappings unused for a while.
    last_stored_at: Mapped[datetime] = created_at_column()


class MappingField(Base):
    """Flattened fields of each mapping: answers "which indices have field X, and with which type?"."""

    __tablename__ = "mapping_fields"
    __table_args__ = (Index("ix_mapping_fields_path", "path"),)

    hash: Mapped[str] = mapped_column(ForeignKey("mapping_blobs.hash", ondelete="CASCADE"), primary_key=True)
    path: Mapped[str] = mapped_column(String(512), primary_key=True)
    type: Mapped[str] = mapped_column(String(64))
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")


class FamilyMappingVersion(Base):
    """Each distinct mapping a family's indices have had: its mapping history, kept after the indices go."""

    __tablename__ = "family_mapping_versions"

    cluster_id: Mapped[int] = mapped_column(ForeignKey(CLUSTER_FK, ondelete="CASCADE"), primary_key=True)
    family_key: Mapped[str] = mapped_column(String(400), primary_key=True)
    hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    first_index: Mapped[str] = mapped_column(String(300))
    first_index_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DiskUsageReport(Base):
    """An on-demand analysis of the disk space each field of one index takes."""

    __tablename__ = "disk_usage_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    cluster_id: Mapped[int] = mapped_column(ForeignKey(CLUSTER_FK, ondelete="CASCADE"), index=True)
    family_key: Mapped[str | None] = mapped_column(String(400))
    index_name: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(16))  # running | done | failed
    requested_by: Mapped[str | None] = mapped_column(String(128))
    requested_at: Mapped[datetime] = created_at_column()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)
