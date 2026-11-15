"""Inventory: clusters, collectors, current state of nodes/indices/data streams/families/objects,
content-addressed mappings and the change-event timeline.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-15 10:04:39.797426
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "collectors",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("zone", sa.String(length=64), nullable=True),
        sa.Column("token_hash", sa.String(length=128), nullable=True),
        sa.Column("version", sa.String(length=32), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_collectors")),
        sa.UniqueConstraint("name", name=op.f("uq_collectors_name")),
    )
    op.create_table(
        "mapping_blobs",
        sa.Column("hash", sa.String(length=64), nullable=False),
        sa.Column("body", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("field_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("hash", name=op.f("pk_mapping_blobs")),
    )
    op.create_table(
        "clusters",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("environment_id", sa.Integer(), nullable=False),
        sa.Column("collector_id", sa.Integer(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("hosts", postgresql.ARRAY(sa.String(length=512)), nullable=False),
        sa.Column("kibana_url", sa.String(length=512), nullable=True),
        sa.Column("auth_type", sa.String(length=16), server_default="basic", nullable=False),
        sa.Column("credentials_enc", sa.Text(), nullable=True),
        sa.Column("ca_pem", sa.Text(), nullable=True),
        sa.Column("tls_mode", sa.String(length=16), server_default="strict", nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("cluster_uuid", sa.String(length=64), nullable=True),
        sa.Column("es_cluster_name", sa.String(length=256), nullable=True),
        sa.Column("version", sa.String(length=32), nullable=True),
        sa.Column("license_type", sa.String(length=32), nullable=True),
        sa.Column("license_status", sa.String(length=32), nullable=True),
        sa.Column("license_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("health", sa.String(length=16), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("status_message", sa.Text(), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "capabilities", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["collector_id"],
            ["collectors.id"],
            name=op.f("fk_clusters_collector_id_collectors"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["environment_id"],
            ["environments.id"],
            name=op.f("fk_clusters_environment_id_environments"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_clusters")),
        sa.UniqueConstraint("slug", name=op.f("uq_clusters_slug")),
    )
    op.create_index(op.f("ix_clusters_cluster_uuid"), "clusters", ["cluster_uuid"], unique=False)
    op.create_index(op.f("ix_clusters_collector_id"), "clusters", ["collector_id"], unique=False)
    op.create_index(op.f("ix_clusters_environment_id"), "clusters", ["environment_id"], unique=False)
    op.create_table(
        "mapping_fields",
        sa.Column("hash", sa.String(length=64), nullable=False),
        sa.Column("path", sa.String(length=512), nullable=False),
        sa.Column("type", sa.String(length=64), nullable=False),
        sa.Column("params", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.ForeignKeyConstraint(
            ["hash"],
            ["mapping_blobs.hash"],
            name=op.f("fk_mapping_fields_hash_mapping_blobs"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("hash", "path", name=op.f("pk_mapping_fields")),
    )
    op.create_index("ix_mapping_fields_path", "mapping_fields", ["path"], unique=False)
    op.create_table(
        "change_events",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("cluster_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("object_kind", sa.String(length=32), nullable=False),
        sa.Column("object_name", sa.String(length=400), nullable=False),
        sa.Column("family_key", sa.String(length=400), nullable=True),
        sa.Column("severity", sa.String(length=16), server_default="info", nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("actor", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(
            ["cluster_id"],
            ["clusters.id"],
            name=op.f("fk_change_events_cluster_id_clusters"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_change_events")),
    )
    op.create_index(op.f("ix_change_events_cluster_id"), "change_events", ["cluster_id"], unique=False)
    op.create_index(op.f("ix_change_events_kind"), "change_events", ["kind"], unique=False)
    op.create_index(op.f("ix_change_events_ts"), "change_events", ["ts"], unique=False)
    op.create_table(
        "cluster_state",
        sa.Column("cluster_id", sa.Integer(), nullable=False),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("baselines", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("jobs", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["cluster_id"],
            ["clusters.id"],
            name=op.f("fk_cluster_state_cluster_id_clusters"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("cluster_id", name=op.f("pk_cluster_state")),
    )
    op.create_table(
        "es_data_streams",
        sa.Column("cluster_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("ds_type", sa.String(length=16), nullable=True),
        sa.Column("dataset", sa.String(length=200), nullable=True),
        sa.Column("namespace", sa.String(length=100), nullable=True),
        sa.Column("template", sa.String(length=300), nullable=True),
        sa.Column("ilm_policy", sa.String(length=300), nullable=True),
        sa.Column("lifecycle", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("managed_by", sa.String(length=64), nullable=True),
        sa.Column("index_mode", sa.String(length=16), nullable=True),
        sa.Column("generation", sa.Integer(), nullable=True),
        sa.Column("backing_count", sa.Integer(), nullable=True),
        sa.Column("write_index", sa.String(length=300), nullable=True),
        sa.Column("health", sa.String(length=16), nullable=True),
        sa.Column("hidden", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("system", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("store_bytes", sa.BigInteger(), nullable=True),
        sa.Column("max_timestamp", sa.DateTime(timezone=True), nullable=True),
        sa.Column("meta", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "first_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["cluster_id"],
            ["clusters.id"],
            name=op.f("fk_es_data_streams_cluster_id_clusters"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("cluster_id", "name", name=op.f("pk_es_data_streams")),
    )
    op.create_table(
        "es_families",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("cluster_id", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(length=400), nullable=False),
        sa.Column("name", sa.String(length=400), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("pattern", sa.String(length=400), nullable=False),
        sa.Column("template", sa.String(length=300), nullable=True),
        sa.Column("index_count", sa.Integer(), nullable=False),
        sa.Column("docs_count", sa.BigInteger(), nullable=False),
        sa.Column("store_bytes", sa.BigInteger(), nullable=False),
        sa.Column("pri_store_bytes", sa.BigInteger(), nullable=False),
        sa.Column("shards", sa.Integer(), nullable=False),
        sa.Column("index_mode", sa.String(length=16), nullable=True),
        sa.Column("content", sa.String(length=16), nullable=True),
        sa.Column("ds_type", sa.String(length=16), nullable=True),
        sa.Column("newest_index", sa.String(length=300), nullable=True),
        sa.Column("oldest_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("newest_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lifecycle_policy", sa.String(length=300), nullable=True),
        sa.Column("lifecycle_errors", sa.Integer(), nullable=False),
        sa.Column("mapping_variants", sa.Integer(), nullable=False),
        sa.Column("max_field_count", sa.Integer(), nullable=True),
        sa.Column(
            "type_conflicts", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
        sa.Column("indexing_rate", sa.Float(), nullable=True),
        sa.Column("search_rate", sa.Float(), nullable=True),
        sa.Column("hidden", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["cluster_id"],
            ["clusters.id"],
            name=op.f("fk_es_families_cluster_id_clusters"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_es_families")),
        sa.UniqueConstraint("cluster_id", "key", name="uq_es_families_cluster_key"),
    )
    op.create_index(op.f("ix_es_families_cluster_id"), "es_families", ["cluster_id"], unique=False)
    op.create_table(
        "es_indices",
        sa.Column("cluster_id", sa.Integer(), nullable=False),
        sa.Column("uuid", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("data_stream", sa.String(length=300), nullable=True),
        sa.Column("family_key", sa.String(length=400), nullable=True),
        sa.Column("health", sa.String(length=16), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=True),
        sa.Column("hidden", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("system", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("primaries", sa.Integer(), nullable=True),
        sa.Column("replicas", sa.Integer(), nullable=True),
        sa.Column("docs_count", sa.BigInteger(), nullable=True),
        sa.Column("docs_deleted", sa.BigInteger(), nullable=True),
        sa.Column("top_level_docs", sa.BigInteger(), nullable=True),
        sa.Column("store_bytes", sa.BigInteger(), nullable=True),
        sa.Column("pri_store_bytes", sa.BigInteger(), nullable=True),
        sa.Column("created_at_es", sa.DateTime(timezone=True), nullable=True),
        sa.Column("index_mode", sa.String(length=16), nullable=True),
        sa.Column("content", sa.String(length=16), nullable=True),
        sa.Column("ds_type", sa.String(length=16), nullable=True),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("aliases", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False),
        sa.Column("lifecycle", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("lifecycle_error", sa.String(length=1000), nullable=True),
        sa.Column("mapping_hash", sa.String(length=64), nullable=True),
        sa.Column("field_count", sa.Integer(), nullable=True),
        sa.Column("fields_limit", sa.Integer(), nullable=True),
        sa.Column("has_nested", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("mapping_version", sa.BigInteger(), nullable=True),
        sa.Column("settings_version", sa.BigInteger(), nullable=True),
        sa.Column("aliases_version", sa.BigInteger(), nullable=True),
        sa.Column("counters", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("indexing_rate", sa.Float(), nullable=True),
        sa.Column("search_rate", sa.Float(), nullable=True),
        sa.Column("query_latency_ms", sa.Float(), nullable=True),
        sa.Column(
            "first_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["cluster_id"],
            ["clusters.id"],
            name=op.f("fk_es_indices_cluster_id_clusters"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("cluster_id", "uuid", name=op.f("pk_es_indices")),
    )
    op.create_index("ix_es_indices_cluster_family", "es_indices", ["cluster_id", "family_key"], unique=False)
    op.create_index("ix_es_indices_cluster_name", "es_indices", ["cluster_id", "name"], unique=False)
    op.create_table(
        "es_nodes",
        sa.Column("cluster_id", sa.Integer(), nullable=False),
        sa.Column("node_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("host", sa.String(length=256), nullable=True),
        sa.Column("ip", sa.String(length=64), nullable=True),
        sa.Column("version", sa.String(length=32), nullable=True),
        sa.Column("roles", postgresql.ARRAY(sa.String(length=32)), server_default="{}", nullable=False),
        sa.Column("attributes", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("os", sa.String(length=128), nullable=True),
        sa.Column("jvm_version", sa.String(length=64), nullable=True),
        sa.Column("cpu_count", sa.Integer(), nullable=True),
        sa.Column("heap_max_bytes", sa.BigInteger(), nullable=True),
        sa.Column("stats", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column(
            "first_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("left_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["cluster_id"], ["clusters.id"], name=op.f("fk_es_nodes_cluster_id_clusters"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("cluster_id", "node_id", name=op.f("pk_es_nodes")),
    )
    op.create_table(
        "es_objects",
        sa.Column("cluster_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("hash", sa.String(length=64), nullable=False),
        sa.Column("body", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("info", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False),
        sa.Column("managed_by_esm", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("builtin", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "first_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["cluster_id"],
            ["clusters.id"],
            name=op.f("fk_es_objects_cluster_id_clusters"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("cluster_id", "kind", "name", name=op.f("pk_es_objects")),
    )

    # The built-in collector: the central worker. Agents for isolated zones are added in M2.
    op.execute("INSERT INTO collectors (name, kind, zone) VALUES ('central', 'central', 'central')")


def downgrade() -> None:
    op.drop_table("es_objects")
    op.drop_table("es_nodes")
    op.drop_index("ix_es_indices_cluster_name", table_name="es_indices")
    op.drop_index("ix_es_indices_cluster_family", table_name="es_indices")
    op.drop_table("es_indices")
    op.drop_index(op.f("ix_es_families_cluster_id"), table_name="es_families")
    op.drop_table("es_families")
    op.drop_table("es_data_streams")
    op.drop_table("cluster_state")
    op.drop_index(op.f("ix_change_events_ts"), table_name="change_events")
    op.drop_index(op.f("ix_change_events_kind"), table_name="change_events")
    op.drop_index(op.f("ix_change_events_cluster_id"), table_name="change_events")
    op.drop_table("change_events")
    op.drop_index("ix_mapping_fields_path", table_name="mapping_fields")
    op.drop_table("mapping_fields")
    op.drop_index(op.f("ix_clusters_environment_id"), table_name="clusters")
    op.drop_index(op.f("ix_clusters_collector_id"), table_name="clusters")
    op.drop_index(op.f("ix_clusters_cluster_uuid"), table_name="clusters")
    op.drop_table("clusters")
    op.drop_table("mapping_blobs")
    op.drop_table("collectors")
