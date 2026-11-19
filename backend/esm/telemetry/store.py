"""The telemetry store: history behind every chart, kept in Elasticsearch time series data streams.

Raw samples are kept for `downsample_after_days`, then ILM downsamples them to hourly points, and deletes
them after `retention_days`. Documents with the same series and timestamp are deduplicated by
Elasticsearch, so re-sending a batch (e.g. after a retry) is harmless.
"""

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from esm.es import api
from esm.es.client import ClusterConnection, ESClient, ESError
from esm.i18n import t

GAUGE = "gauge"
BULK_DOCS = 2000
MSEARCH_BATCH = 50
STREAMS: dict[str, dict[str, Any]] = {
    "cluster-metrics": {
        "dimensions": ["cluster.id"],
        "keywords": ["cluster.slug", "env"],
        "metrics": [
            "health.code",
            "nodes.count",
            "nodes.data",
            "shards.active",
            "shards.unassigned",
            "shards.relocating",
            "shards.initializing",
            "tasks.pending",
            "jvm.heap_pct_max",
            "cpu.pct_max",
            "disk.used_pct_max",
            "disk.available_bytes",
            "docs.count",
            "store.bytes",
            "store.primary_bytes",
            "indexing.rate",
            "search.rate",
        ],
    },
    "node-metrics": {
        "dimensions": ["cluster.id", "node.id"],
        "keywords": ["cluster.slug", "env", "node.name"],
        "metrics": [
            "jvm.heap_pct",
            "cpu.pct",
            "load.1m",
            "disk.used_pct",
            "disk.available_bytes",
            "shards.count",
            "thread_pool.write_rejected",
            "thread_pool.search_rejected",
        ],
    },
    "family-metrics": {
        "dimensions": ["cluster.id", "family.key"],
        "keywords": ["cluster.slug", "env", "family.name"],
        "metrics": [
            "docs.count",
            "store.bytes",
            "store.primary_bytes",
            "indexing.rate",
            "search.rate",
            "indices.count",
        ],
    },
}
KEYWORD = {"type": "keyword"}
# Who did what (esm.audit): requests counted per minute, and the events kept one by one. Plain data streams:
# a window that is read again writes documents with the same ids, which Elasticsearch refuses (409).
AUDIT_STREAMS: dict[str, dict[str, Any]] = {
    "audit-activity": {
        "@timestamp": {"type": "date"},
        "cluster": {"properties": {"id": KEYWORD, "slug": KEYWORD}},
        "env": KEYWORD,
        "principal": {"properties": {k: KEYWORD for k in ("key", "type", "name", "realm", "owner")}},
        "category": KEYWORD,
        "action": KEYWORD,
        "outcome": KEYWORD,
        "target": {"properties": {"family": KEYWORD, "name": KEYWORD}},
        "origin": {"properties": {"ip": KEYWORD, "type": KEYWORD}},
        "requests": {"type": "long"},
    },
    "audit-events": {
        "@timestamp": {"type": "date"},
        "cluster": {"properties": {"id": KEYWORD, "slug": KEYWORD}},
        "env": KEYWORD,
        **{k: KEYWORD for k in ("kind", "outcome", "category", "event_action", "layer", "action")},
        "request": {"properties": {"id": KEYWORD, "name": KEYWORD}},
        "principal": {"properties": {k: KEYWORD for k in ("key", "type", "name", "realm", "owner", "roles")}},
        "run_by": KEYWORD,
        "origin": {"properties": {"ip": KEYWORD, "type": KEYWORD}},
        "indices": KEYWORD,
        "target": {"properties": {"family": KEYWORD}},
        "url": {"properties": {"path": KEYWORD}},
        "http": {"properties": {"method": KEYWORD}},
        "change": {
            "properties": {
                "op": KEYWORD,
                "object": KEYWORD,
                "name": KEYWORD,
                "details": {"type": "object", "enabled": False},
            }
        },
        "automatic": {"type": "boolean"},
        "opaque_id": KEYWORD,
        "trace_id": KEYWORD,
        "summary": {"type": "text"},
        "source": {"properties": {"doc": KEYWORD}},
    },
}
MIN_VERSION = (8, 7, 0)  # time series data streams
# Buckets are never finer than the slowest collection job (indices, every 5 minutes): finer buckets would
# leave most of them empty and draw the series as loose dots.
INTERVALS = [
    ("5m", 300),
    ("15m", 900),
    ("30m", 1800),
    ("1h", 3600),
    ("3h", 10800),
    ("6h", 21600),
    ("12h", 43200),
    ("1d", 86400),
]


@dataclass(frozen=True)
class TelemetryConfig:
    conn: ClusterConnection
    prefix: str = "esm"
    replicas: int = 1
    retention_days: int = 400
    downsample_after_days: int = 30


def _put(properties: dict[str, Any], path: str, mapping: dict[str, Any]) -> None:
    node = properties
    *parents, leaf = path.split(".")
    for part in parents:
        node = node.setdefault(part, {"properties": {}})["properties"]
    node[leaf] = mapping


def index_template(config: TelemetryConfig, stream: str) -> dict[str, Any]:
    spec = STREAMS[stream]
    properties: dict[str, Any] = {"@timestamp": {"type": "date"}}
    for path in spec["dimensions"]:
        _put(properties, path, {"type": "keyword", "time_series_dimension": True})
    for path in spec["keywords"]:
        _put(properties, path, {"type": "keyword"})
    for path in spec["metrics"]:
        _put(properties, path, {"type": "double", "time_series_metric": GAUGE})
    return {
        "index_patterns": [f"{config.prefix}-{stream}*"],
        "data_stream": {},
        "priority": 300,
        "template": {
            "settings": {
                "index.mode": "time_series",
                "index.routing_path": spec["dimensions"],
                "index.number_of_shards": 1,
                "index.number_of_replicas": config.replicas,
                "index.lifecycle.name": f"{config.prefix}-metrics",
            },
            "mappings": {"dynamic": "false", "properties": properties},
        },
        "_meta": {"managed_by": "esm", "description": f"ES Manager telemetry: {stream}"},
    }


def lifecycle_policy(config: TelemetryConfig) -> dict[str, Any]:
    return {
        "policy": {
            "phases": {
                "hot": {"actions": {"rollover": {"max_age": "1d", "max_primary_shard_size": "50gb"}}},
                "warm": {
                    "min_age": f"{config.downsample_after_days}d",
                    "actions": {"downsample": {"fixed_interval": "1h"}},
                },
                "delete": {"min_age": f"{config.retention_days}d", "actions": {"delete": {}}},
            },
            "_meta": {"managed_by": "esm"},
        }
    }


def audit_template(config: TelemetryConfig, stream: str) -> dict[str, Any]:
    return {
        "index_patterns": [f"{config.prefix}-{stream}*"],
        "data_stream": {},
        "priority": 300,
        "template": {
            "settings": {
                "index.number_of_shards": 1,
                "index.number_of_replicas": config.replicas,
                "index.lifecycle.name": f"{config.prefix}-audit",
                "index.codec": "best_compression",
            },
            "mappings": {"dynamic": "false", "properties": AUDIT_STREAMS[stream]},
        },
        "_meta": {"managed_by": "esm", "description": f"ES Manager who did what: {stream}"},
    }


def audit_policy(config: TelemetryConfig) -> dict[str, Any]:
    return {
        "policy": {
            "phases": {
                "hot": {"actions": {"rollover": {"max_age": "30d", "max_primary_shard_size": "50gb"}}},
                "delete": {"min_age": f"{config.retention_days}d", "actions": {"delete": {}}},
            },
            "_meta": {"managed_by": "esm"},
        }
    }


def _strip_none(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip_none(v) for k, v in value.items() if v is not None}
    return value


def pick_interval(start: datetime, end: datetime, points: int = 150) -> str:
    wanted = (end - start).total_seconds() / points
    for name, seconds in INTERVALS:
        if seconds >= wanted:
            return name
    return INTERVALS[-1][0]


class TelemetryStore:
    def __init__(self, config: TelemetryConfig, *, ca_bundle: Path | None = None) -> None:
        self.config = config
        self._es = ESClient(config.conn, ca_bundle=ca_bundle)

    async def aclose(self) -> None:
        await self._es.aclose()

    async def bootstrap(self) -> dict[str, Any]:
        """Create (or update) the lifecycle policy and the index templates. Safe to repeat."""
        info = await api.info(self._es)
        version = info.get("version", {}).get("number", "")
        if api.parse_version(version) < MIN_VERSION:
            raise ValueError(
                t(
                    "The telemetry store needs Elasticsearch 8.7 or newer (this cluster runs {version}).",
                    version=version,
                )
            )
        await self._es.put(f"/_ilm/policy/{self.config.prefix}-metrics", lifecycle_policy(self.config))
        for stream in STREAMS:
            await self._es.put(
                f"/_index_template/{self.config.prefix}-{stream}", index_template(self.config, stream)
            )
        await self.bootstrap_audit()
        return {
            "version": version,
            "cluster": info.get("cluster_name"),
            "streams": [f"{self.config.prefix}-{s}" for s in (*STREAMS, *AUDIT_STREAMS)],
        }

    async def bootstrap_audit(self) -> None:
        """The audit streams' policy and templates (the audit reader also runs it, for older stores)."""
        await self._es.put(f"/_ilm/policy/{self.config.prefix}-audit", audit_policy(self.config))
        for stream in AUDIT_STREAMS:
            await self._es.put(
                f"/_index_template/{self.config.prefix}-{stream}", audit_template(self.config, stream)
            )

    async def write_with_ids(
        self, stream: str, documents: list[tuple[str, dict[str, Any]]], *, visible: bool = False
    ) -> dict[str, int]:
        """Create documents with the given ids; a document that is already there (409) counts as written.
        Raises on any other failure, so the caller can repeat the whole batch. visible: return only once
        searches find them (for what is matched right after it is written)."""
        written = failed = 0
        index = f"{self.config.prefix}-{stream}"
        for start in range(0, len(documents), BULK_DOCS):
            lines: list[str] = []
            for doc_id, doc in documents[start : start + BULK_DOCS]:
                lines.append(json.dumps({"create": {"_index": index, "_id": doc_id}}))
                lines.append(json.dumps(_strip_none(doc), default=str))
            result = await self._es.request(
                "POST",
                "/_bulk",
                params={"refresh": "wait_for"} if visible else None,
                content="\n".join(lines) + "\n",
                content_type="application/x-ndjson",
            )
            first_error = None
            for entry in result.get("items", []):
                outcome = next(iter(entry.values()))
                status = outcome.get("status", 500)
                if status >= 300 and status != 409:
                    failed += 1
                    first_error = first_error or (outcome.get("error") or {}).get("reason")
                else:
                    written += 1
            if failed:
                raise ESError(
                    500, "bulk_partial_failure", f"{failed} {stream} documents rejected: {first_error}"
                )
        return {"written": written, "failed": failed}

    async def msearch(self, stream: str, bodies: list[dict[str, Any]]) -> list[dict[str, Any] | None]:
        """Several searches on one stream; None for a search that failed."""
        index = f"{self.config.prefix}-{stream}"
        answers: list[dict[str, Any] | None] = []
        for start in range(0, len(bodies), MSEARCH_BATCH):
            lines: list[str] = []
            for body in bodies[start : start + MSEARCH_BATCH]:
                lines.append(json.dumps({"index": index, "ignore_unavailable": True}))
                lines.append(json.dumps(body, default=str))
            result = await self._es.request(
                "POST", "/_msearch", content="\n".join(lines) + "\n", content_type="application/x-ndjson"
            )
            answers.extend(None if "error" in r else r for r in result.get("responses", []))
        return answers

    async def search(self, stream: str, body: dict[str, Any]) -> dict[str, Any]:
        """A search on one of the store's streams; an empty answer while the stream does not exist yet."""
        try:
            data: dict[str, Any] = await self._es.post(
                f"/{self.config.prefix}-{stream}/_search", body, ignore_unavailable=True
            )
        except ESError as exc:
            if exc.status == 404:
                return {}
            raise
        return data or {}

    async def write(self, documents: list[tuple[str, dict[str, Any]]]) -> dict[str, int]:
        lines: list[str] = []
        for stream, doc in documents:
            lines.append(json.dumps({"create": {"_index": f"{self.config.prefix}-{stream}"}}))
            lines.append(json.dumps(_strip_none(doc)))
        if not lines:
            return {"written": 0, "failed": 0}
        result = await self._es.request(
            "POST", "/_bulk", content="\n".join(lines) + "\n", content_type="application/x-ndjson"
        )
        failed = 0
        first_error = None
        for entry in result.get("items", []):
            outcome = next(iter(entry.values()))
            status = outcome.get("status", 500)
            if status >= 300 and status != 409:  # 409 = same sample already stored
                failed += 1
                first_error = first_error or (outcome.get("error") or {}).get("reason")
        if failed and first_error:
            raise ESError(
                500, "bulk_partial_failure", f"{failed} telemetry documents rejected: {first_error}"
            )
        return {"written": len(documents) - failed, "failed": failed}

    async def sum_series(
        self,
        stream: str,
        entities: list[dict[str, str]],
        metrics: list[tuple[str, str]],
        start: datetime,
        end: datetime,
    ) -> dict[str, Any]:
        """Like series, summed over several entities (e.g. a project's families): per bucket, each entity's
        own value (max, avg...) first, then their sum."""
        interval = pick_interval(start, end)
        if not entities:
            return {"interval": interval, "timestamps": [], "series": {field: [] for field, _ in metrics}}
        keys = list(entities[0])
        query = {
            "size": 0,
            "query": {
                "bool": {
                    "filter": [{"range": {"@timestamp": {"gte": start.isoformat(), "lte": end.isoformat()}}}],
                    "should": [
                        {"bool": {"filter": [{"term": {k: v}} for k, v in entity.items()]}}
                        for entity in entities
                    ],
                    "minimum_should_match": 1,
                }
            },
            "aggs": {
                "t": {
                    "date_histogram": {
                        "field": "@timestamp",
                        "fixed_interval": interval,
                        "min_doc_count": 0,
                        "extended_bounds": {
                            "min": int(start.timestamp() * 1000),
                            "max": int(end.timestamp() * 1000),
                        },
                    },
                    "aggs": {
                        "e": {
                            "multi_terms": {
                                "terms": [{"field": k} for k in keys],
                                "size": len(entities) + 10,
                            },
                            "aggs": {
                                f"m{i}": {agg: {"field": field}} for i, (field, agg) in enumerate(metrics)
                            },
                        },
                        **{f"s{i}": {"sum_bucket": {"buckets_path": f"e>m{i}"}} for i in range(len(metrics))},
                    },
                }
            },
        }
        try:
            data = await self._es.post(
                f"/{self.config.prefix}-{stream}/_search", query, ignore_unavailable=True
            )
        except ESError as exc:
            if exc.status == 404:
                data = {}
            else:
                raise
        buckets = (data.get("aggregations") or {}).get("t", {}).get("buckets", [])
        return {
            "interval": interval,
            "timestamps": [b["key"] for b in buckets],
            "series": {
                # A bucket where no entity reported stays a gap, not a zero.
                field: [
                    b.get(f"s{i}", {}).get("value") if b.get("e", {}).get("buckets") else None
                    for b in buckets
                ]
                for i, (field, _) in enumerate(metrics)
            },
        }

    async def series(
        self,
        stream: str,
        filters: dict[str, str],
        metrics: list[tuple[str, str]],
        start: datetime,
        end: datetime,
    ) -> dict[str, Any]:
        """Bucketed values for charts: {"interval", "timestamps": [...], "series": {field: [...]}}."""
        interval = pick_interval(start, end)
        query = {
            "size": 0,
            "query": {
                "bool": {
                    "filter": [
                        *({"term": {field: value}} for field, value in filters.items()),
                        {"range": {"@timestamp": {"gte": start.isoformat(), "lte": end.isoformat()}}},
                    ]
                }
            },
            "aggs": {
                "t": {
                    "date_histogram": {
                        "field": "@timestamp",
                        "fixed_interval": interval,
                        "min_doc_count": 0,
                        "extended_bounds": {
                            "min": int(start.timestamp() * 1000),
                            "max": int(end.timestamp() * 1000),
                        },
                    },
                    "aggs": {f"m{i}": {agg: {"field": field}} for i, (field, agg) in enumerate(metrics)},
                }
            },
        }
        try:
            data = await self._es.post(
                f"/{self.config.prefix}-{stream}/_search", query, ignore_unavailable=True
            )
        except ESError as exc:
            if exc.status == 404:
                data = {}
            else:
                raise
        buckets = (data.get("aggregations") or {}).get("t", {}).get("buckets", [])
        return {
            "interval": interval,
            "timestamps": [b["key"] for b in buckets],
            "series": {
                field: [b.get(f"m{i}", {}).get("value") for b in buckets]
                for i, (field, _) in enumerate(metrics)
            },
        }
