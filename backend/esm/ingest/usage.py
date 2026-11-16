"""Field usage: which fields searches actually touch, per family, from its newest indices.

Elasticsearch counts accesses per shard since the shard started (a restart or relocation resets the
counters), so every figure comes with the date counting started. Fields missing from the answer were not
touched at all in that time.
"""

from typing import Any

from sqlalchemy import select

from esm.db.models import EsFamily, EsIndex
from esm.ingest.context import IngestContext, from_millis

# Elasticsearch's own metadata fields, reported alongside the mapped ones.
METADATA_FIELDS = frozenset(
    {
        "_id",
        "_index",
        "_source",
        "_routing",
        "_seq_no",
        "_primary_term",
        "_version",
        "_ignored",
        "_ignored_source",
        "_field_names",
        "_tsid",
        "_ts_routing_hash",
        "_data_stream_timestamp",
        "_doc_count",
        "_nested_path",
        "_tier",
        "_feature",
        "_recovery_source",
    }
)


def _add(total: dict[str, int], stats: dict[str, Any]) -> None:
    inverted = stats.get("inverted_index") or {}
    total["any"] += int(stats.get("any") or 0)
    # Which data structure was read. Doc values serve aggregations, sorting and scripts - and, in indices
    # with synthetic _source (logsdb, time series), also filters and the documents returned in results.
    total["search"] += int(inverted.get("terms") or 0) + int(stats.get("points") or 0)
    total["doc_values"] += int(stats.get("doc_values") or 0)
    total["stored"] += int(stats.get("stored_fields") or 0)
    total["knn"] += int(stats.get("knn_vectors") or 0)


def summarize(indices: dict[str, Any], family_of: dict[str, str]) -> dict[str, dict[str, Any]]:
    """{family key: {"fields": {path: counts}, "since": ms, "indices": n}} from per-index answers."""
    out: dict[str, dict[str, Any]] = {}
    for index, body in indices.items():
        key = family_of.get(index)
        if not key or not isinstance(body, dict):
            continue
        family = out.setdefault(key, {"fields": {}, "since": None, "indices": 0})
        family["indices"] += 1
        for shard in body.get("shards") or []:
            started = shard.get("tracking_started_at_millis")
            if started:  # every shard has counted at least since the latest start
                family["since"] = max(family["since"] or 0, int(started))
            for path, stats in ((shard.get("stats") or {}).get("fields") or {}).items():
                if path in METADATA_FIELDS or not isinstance(stats, dict):
                    continue
                total = family["fields"].setdefault(
                    path, {"any": 0, "search": 0, "doc_values": 0, "stored": 0, "knn": 0}
                )
                _add(total, stats)
    return out


async def apply_usage(ctx: IngestContext, item: dict[str, Any]) -> None:
    indices = item.get("indices") or {}
    if not indices:
        return
    rows = await ctx.db.execute(
        select(EsIndex.name, EsIndex.family_key).where(
            EsIndex.cluster_id == ctx.cluster.id,
            EsIndex.deleted_at.is_(None),
            EsIndex.name.in_(list(indices)),
        )
    )
    summary = summarize(indices, {name: key for name, key in rows if key})
    if not summary:
        return
    families = await ctx.db.scalars(
        select(EsFamily).where(EsFamily.cluster_id == ctx.cluster.id, EsFamily.key.in_(list(summary)))
    )
    for fam in families:
        found = summary[fam.key]
        fam.field_usage = found["fields"]
        fam.field_usage_since = from_millis(found["since"])
        fam.field_usage_at = ctx.now
