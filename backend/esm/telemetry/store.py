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

GAUGE = "gauge"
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
                f"The telemetry store needs Elasticsearch 8.7 or newer (this cluster runs {version})."
            )
        await self._es.put(f"/_ilm/policy/{self.config.prefix}-metrics", lifecycle_policy(self.config))
        for stream in STREAMS:
            await self._es.put(
                f"/_index_template/{self.config.prefix}-{stream}", index_template(self.config, stream)
            )
        return {
            "version": version,
            "cluster": info.get("cluster_name"),
            "streams": [f"{self.config.prefix}-{s}" for s in STREAMS],
        }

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
