"""Queries behind the audit pages, on the telemetry store's audit streams, and what their answers mean."""

import base64
import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from esm.audit.events import CATEGORIES

# Bucket sizes for the timelines: about a hundred bars whatever the range (counts are per minute).
INTERVALS = [
    ("1m", 60),
    ("5m", 300),
    ("15m", 900),
    ("30m", 1800),
    ("1h", 3600),
    ("3h", 10800),
    ("6h", 21600),
    ("12h", 43200),
    ("1d", 86400),
]
TOP_PRINCIPALS = 50
TOP_TARGETS = 30
REFUSED = ("denied", "failed")
EVENT_KINDS = ("security", "admin", "denied", "failed", "run_as")


def interval_for(start: datetime, end: datetime, points: int = 100) -> str:
    wanted = (end - start).total_seconds() / points
    return next((name for name, seconds in INTERVALS if seconds >= wanted), INTERVALS[-1][0])


@dataclass
class Filters:
    start: datetime
    end: datetime
    cluster_ids: list[int] | None = None  # None: every cluster
    environment: str | None = None
    principal: str | None = None
    families: list[str] | None = None  # a project's index patterns (None: no such filter)
    category: str | None = None
    outcome: str | None = None
    extra: list[dict[str, Any]] = field(default_factory=list)

    def query(self) -> dict[str, Any]:
        clauses: list[dict[str, Any]] = [
            {"range": {"@timestamp": {"gte": self.start.isoformat(), "lte": self.end.isoformat()}}}
        ]
        if self.cluster_ids is not None:
            clauses.append({"terms": {"cluster.id": [str(c) for c in self.cluster_ids]}})
        if self.environment:
            clauses.append({"term": {"env": self.environment}})
        if self.principal:
            clauses.append({"term": {"principal.key": self.principal}})
        if self.families is not None:
            clauses.append({"terms": {"target.family": self.families}})
        if self.category:
            clauses.append({"term": {"category": self.category}})
        if self.outcome:
            clauses.append({"term": {"outcome": self.outcome}})
        return {"bool": {"filter": clauses + self.extra}}


REQUESTS = {"n": {"sum": {"field": "requests"}}}


def _by_outcome() -> dict[str, Any]:
    return {"terms": {"field": "outcome", "size": 5}, "aggs": REQUESTS}


def _by_category() -> dict[str, Any]:
    return {"terms": {"field": "category", "size": len(CATEGORIES)}, "aggs": REQUESTS}


def _timeline(filters: Filters, interval: str) -> dict[str, Any]:
    return {
        "date_histogram": {
            "field": "@timestamp",
            "fixed_interval": interval,
            "min_doc_count": 0,
            "extended_bounds": {
                "min": int(filters.start.timestamp() * 1000),
                "max": int(filters.end.timestamp() * 1000),
            },
        },
        "aggs": {
            "categories": _by_category(),
            "refused": {"filter": {"terms": {"outcome": list(REFUSED)}}, "aggs": REQUESTS},
        },
    }


def summary_query(filters: Filters, interval: str) -> dict[str, Any]:
    return {
        "size": 0,
        "query": filters.query(),
        "aggs": {
            "outcomes": _by_outcome(),
            "categories": {**_by_category(), "aggs": {**REQUESTS, "outcomes": _by_outcome()}},
            "timeline": _timeline(filters, interval),
            "principals": {
                "terms": {"field": "principal.key", "size": TOP_PRINCIPALS, "order": {"n": "desc"}},
                "aggs": {
                    **REQUESTS,
                    "categories": _by_category(),
                    "outcomes": _by_outcome(),
                    "last": {"max": {"field": "@timestamp"}},
                    "who": {
                        "top_hits": {"size": 1, "sort": [{"@timestamp": "desc"}], "_source": ["principal"]}
                    },
                    "clusters": {"terms": {"field": "cluster.id", "size": 10}},
                    "ips": {"terms": {"field": "origin.ip", "size": 3}},
                },
            },
            "targets": {
                "multi_terms": {
                    "terms": [{"field": "cluster.id"}, {"field": "target.family"}],
                    "size": TOP_TARGETS,
                    "order": {"n": "desc"},
                },
                "aggs": {
                    **REQUESTS,
                    "principals": {"cardinality": {"field": "principal.key"}},
                    "categories": _by_category(),
                    "refused": {"filter": {"terms": {"outcome": list(REFUSED)}}, "aggs": REQUESTS},
                },
            },
            "patterns": {
                "filter": {"bool": {"must_not": [{"exists": {"field": "target.family"}}]}},
                "aggs": {
                    "names": {
                        "terms": {"field": "target.name", "size": 10, "order": {"n": "desc"}},
                        "aggs": {**REQUESTS, "principals": {"cardinality": {"field": "principal.key"}}},
                    }
                },
            },
        },
    }


def _n(bucket: dict[str, Any]) -> int:
    return int((bucket.get("n") or {}).get("value") or 0)


def _split(agg: dict[str, Any] | None) -> dict[str, int]:
    return {b["key"]: _n(b) for b in (agg or {}).get("buckets", [])}


def _timeline_out(agg: dict[str, Any] | None) -> dict[str, Any]:
    buckets = (agg or {}).get("buckets", [])
    present = sorted({c["key"] for b in buckets for c in b["categories"]["buckets"]})
    return {
        "timestamps": [b["key"] for b in buckets],
        "series": {cat: [_split(b["categories"]).get(cat, 0) for b in buckets] for cat in present},
        "refused": [_n(b["refused"]) for b in buckets],
    }


def parse_summary(data: dict[str, Any]) -> dict[str, Any]:
    aggs = data.get("aggregations") or {}
    outcomes = _split(aggs.get("outcomes"))
    principals = []
    for bucket in (aggs.get("principals") or {}).get("buckets", []):
        hits = bucket["who"]["hits"]["hits"]
        who = (hits[0]["_source"].get("principal") if hits else None) or {}
        by_outcome = _split(bucket["outcomes"])
        principals.append(
            {
                "key": bucket["key"],
                "name": who.get("name") or bucket["key"],
                "type": who.get("type"),
                "realm": who.get("realm"),
                "owner": who.get("owner"),
                "requests": _n(bucket),
                "categories": _split(bucket["categories"]),
                "denied": by_outcome.get("denied", 0),
                "failed": by_outcome.get("failed", 0),
                "last_seen": bucket["last"].get("value_as_string"),
                "cluster_ids": [int(b["key"]) for b in bucket["clusters"]["buckets"]],
                "ips": [b["key"] for b in bucket["ips"]["buckets"]],
            }
        )
    targets = [
        {
            "cluster_id": int(bucket["key"][0]),
            "family_key": bucket["key"][1],
            "requests": _n(bucket),
            "principals": int(bucket["principals"]["value"]),
            "categories": _split(bucket["categories"]),
            "refused": _n(bucket["refused"]),
        }
        for bucket in (aggs.get("targets") or {}).get("buckets", [])
    ]
    patterns = [
        {"name": b["key"], "requests": _n(b), "principals": int(b["principals"]["value"])}
        for b in ((aggs.get("patterns") or {}).get("names") or {}).get("buckets", [])
    ]
    return {
        "requests": sum(outcomes.values()),
        "denied": outcomes.get("denied", 0),
        "failed": outcomes.get("failed", 0),
        "categories": [
            {
                "category": b["key"],
                "requests": _n(b),
                "denied": _split(b["outcomes"]).get("denied", 0),
                "failed": _split(b["outcomes"]).get("failed", 0),
            }
            for b in (aggs.get("categories") or {}).get("buckets", [])
        ],
        "timeline": _timeline_out(aggs.get("timeline")),
        "principals": principals,
        "targets": targets,
        "patterns": patterns,
    }


def principal_query(filters: Filters, interval: str) -> dict[str, Any]:
    return {
        "size": 0,
        "query": filters.query(),
        "aggs": {
            "outcomes": _by_outcome(),
            "timeline": _timeline(filters, interval),
            "actions": {
                "terms": {"field": "action", "size": 30, "order": {"n": "desc"}},
                "aggs": {**REQUESTS, "outcomes": _by_outcome(), "category": {"terms": {"field": "category"}}},
            },
            "targets": {
                "multi_terms": {
                    "terms": [{"field": "cluster.id"}, {"field": "target.family"}],
                    "size": TOP_TARGETS,
                    "order": {"n": "desc"},
                },
                "aggs": {**REQUESTS, "categories": _by_category(), "outcomes": _by_outcome()},
            },
            "ips": {
                "terms": {"field": "origin.ip", "size": 20, "order": {"n": "desc"}},
                "aggs": {**REQUESTS, "last": {"max": {"field": "@timestamp"}}},
            },
            "clusters": {
                "terms": {"field": "cluster.id", "size": 20},
                "aggs": {**REQUESTS, "last": {"max": {"field": "@timestamp"}}},
            },
        },
    }


def parse_principal(data: dict[str, Any]) -> dict[str, Any]:
    aggs = data.get("aggregations") or {}
    outcomes = _split(aggs.get("outcomes"))
    return {
        "requests": sum(outcomes.values()),
        "denied": outcomes.get("denied", 0),
        "failed": outcomes.get("failed", 0),
        "timeline": _timeline_out(aggs.get("timeline")),
        "actions": [
            {
                "action": b["key"],
                "category": (b["category"]["buckets"] or [{"key": None}])[0]["key"],
                "requests": _n(b),
                "denied": _split(b["outcomes"]).get("denied", 0),
                "failed": _split(b["outcomes"]).get("failed", 0),
            }
            for b in (aggs.get("actions") or {}).get("buckets", [])
        ],
        "targets": [
            {
                "cluster_id": int(b["key"][0]),
                "family_key": b["key"][1],
                "requests": _n(b),
                "categories": _split(b["categories"]),
                "denied": _split(b["outcomes"]).get("denied", 0),
            }
            for b in (aggs.get("targets") or {}).get("buckets", [])
        ],
        "ips": [
            {"ip": b["key"], "requests": _n(b), "last_seen": b["last"].get("value_as_string")}
            for b in (aggs.get("ips") or {}).get("buckets", [])
        ],
        "clusters": [
            {"cluster_id": int(b["key"]), "requests": _n(b), "last_seen": b["last"].get("value_as_string")}
            for b in (aggs.get("clusters") or {}).get("buckets", [])
        ],
    }


def encode_cursor(sort: list[Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(sort).encode()).decode()


def decode_cursor(cursor: str) -> list[Any] | None:
    try:
        value = json.loads(base64.urlsafe_b64decode(cursor.encode()))
    except ValueError:
        return None
    return value if isinstance(value, list) else None


def events_query(
    filters: Filters, *, kind: str | None, text: str | None, size: int, after: list[Any] | None
) -> dict[str, Any]:
    query = filters.query()
    if kind:
        query["bool"]["filter"].append({"term": {"kind": kind}})
    if text:
        query["bool"]["filter"].append(
            {"simple_query_string": {"query": text, "fields": ["summary", "indices", "principal.name"]}}
        )
    body: dict[str, Any] = {
        "size": size,
        "query": query,
        "sort": [{"@timestamp": "desc"}, {"source.doc": "desc"}],
    }
    if after:
        body["search_after"] = after
    return body
