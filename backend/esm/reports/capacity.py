"""Disk capacity: how full each cluster is, how fast it fills, when it reaches its low disk watermark (each
data node's, from the cluster settings), and which index patterns grow."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from esm.advisor.facts import is_data_node
from esm.db.models import Cluster, EsFamily, EsNode, EsObject, Project
from esm.reports import es_index_report as core
from esm.telemetry.store import TelemetryStore

WATERMARK = core.DEFAULT_LOW  # the default low watermark: past it, no new shards go to a node
MIN_HISTORY_DAYS = 2  # a slope from less history says little
TOP_FAMILIES = 50


@dataclass
class ClusterCapacity:
    cluster_id: int
    cluster: str
    environment: str
    data_nodes: int
    disk_total: int
    disk_used: int
    fullest_node_pct: float | None
    store_bytes: int | None
    growth_per_day: float | None  # bytes a day, from the stored size's trend
    history_days: float
    days_to_watermark: float | None  # None: not growing, or not enough history
    points: list[tuple[int, float]] = field(default_factory=list)  # (ms, store bytes) behind the trend
    headroom_bytes: int = 0  # what the data nodes may still take before their low watermark
    watermark: dict[str, Any] | None = None  # the low watermark, as the cluster report shows it


def slope(points: list[tuple[int, float]]) -> float | None:
    """Least squares: bytes per day."""
    if len(points) < 3:
        return None
    xs = [t / 86_400_000 for t, _ in points]
    ys = [v for _, v in points]
    mean_x, mean_y = sum(xs) / len(xs), sum(ys) / len(ys)
    spread = sum((x - mean_x) ** 2 for x in xs)
    if spread == 0:
        return None
    return sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True)) / spread


def forecast(headroom: int, per_day: float | None) -> float | None:
    """Days until the data nodes reach their low watermark, at that pace; None when not filling up."""
    if not per_day or per_day <= 0:
        return None
    return max(0.0, headroom / per_day)


async def watermarks(db: AsyncSession) -> dict[int, dict[str, Any]]:
    """Each cluster's low watermark, from its collected settings."""
    rows = await db.execute(
        select(Cluster.id, Cluster.version, EsObject.body).outerjoin(
            EsObject,
            (EsObject.cluster_id == Cluster.id)
            & (EsObject.kind == "cluster_settings")
            & EsObject.deleted_at.is_(None),
        )
    )
    return {
        cluster_id: core.low_watermark(core.disk_settings(body) if body else None, version)
        for cluster_id, version, body in rows.all()
    }


async def capacity(
    db: AsyncSession, store: TelemetryStore | None, start: datetime, end: datetime
) -> list[ClusterCapacity]:
    clusters = list(await db.scalars(select(Cluster).where(Cluster.enabled.is_(True)).order_by(Cluster.name)))
    nodes: dict[int, list[EsNode]] = {}
    for node in await db.scalars(select(EsNode).where(EsNode.left_at.is_(None))):
        if is_data_node(node.roles):
            nodes.setdefault(node.cluster_id, []).append(node)
    limits = await watermarks(db)
    out = []
    for cluster in clusters:
        mine = nodes.get(cluster.id, [])
        total = sum(int((n.stats or {}).get("disk_total") or 0) for n in mine)
        free = sum(int((n.stats or {}).get("disk_available") or 0) for n in mine)
        watermark = limits.get(cluster.id) or core.low_watermark(None, cluster.version)
        headroom = 0
        for n in mine:
            node_total = int((n.stats or {}).get("disk_total") or 0)
            node_used = node_total - int((n.stats or {}).get("disk_available") or 0)
            headroom += max(0, core.watermark_limit(node_total, watermark) - node_used)
        percents = [float(p) for n in mine if (p := (n.stats or {}).get("disk_pct")) is not None]
        fullest = max(percents) if percents else None
        points: list[tuple[int, float]] = []
        if store is not None:
            data = await store.series(
                "cluster-metrics", {"cluster.id": str(cluster.id)}, [("store.bytes", "max")], start, end
            )
            points = [
                (t, v)
                for t, v in zip(data["timestamps"], data["series"]["store.bytes"], strict=True)
                if v is not None
            ]
        history = (points[-1][0] - points[0][0]) / 86_400_000 if len(points) > 1 else 0.0
        per_day = slope(points) if history >= MIN_HISTORY_DAYS else None
        used = total - free
        out.append(
            ClusterCapacity(
                cluster_id=cluster.id,
                cluster=cluster.name,
                environment=cluster.environment.slug,
                data_nodes=len(mine),
                disk_total=total,
                disk_used=used,
                fullest_node_pct=fullest,
                store_bytes=int(points[-1][1]) if points else None,
                growth_per_day=per_day,
                history_days=round(history, 1),
                days_to_watermark=forecast(headroom, per_day) if total else None,
                points=points,
                headroom_bytes=headroom,
                watermark=core.watermark_out(watermark),
            )
        )
    return out


async def family_growth(
    db: AsyncSession, store: TelemetryStore, start: datetime, end: datetime, cluster_id: int | None = None
) -> list[dict[str, Any]]:
    """Index patterns by how much they grew in the time: first and last stored size of each."""
    query: dict[str, Any] = {
        "size": 0,
        "query": {
            "bool": {
                "filter": [
                    {"range": {"@timestamp": {"gte": start.isoformat(), "lte": end.isoformat()}}},
                    {"exists": {"field": "store.bytes"}},
                    *([{"term": {"cluster.id": str(cluster_id)}}] if cluster_id is not None else []),
                ]
            }
        },
        "aggs": {
            "families": {
                "multi_terms": {"terms": [{"field": "cluster.id"}, {"field": "family.key"}], "size": 2000},
                "aggs": {
                    "first": {
                        "top_metrics": {"metrics": {"field": "store.bytes"}, "sort": {"@timestamp": "asc"}}
                    },
                    "last": {
                        "top_metrics": {"metrics": {"field": "store.bytes"}, "sort": {"@timestamp": "desc"}}
                    },
                    "since": {"min": {"field": "@timestamp"}},
                    "until": {"max": {"field": "@timestamp"}},
                },
            }
        },
    }
    data = await store.search("family-metrics", query)
    rows = []
    for bucket in ((data.get("aggregations") or {}).get("families") or {}).get("buckets", []):
        first = bucket["first"]["top"][0]["metrics"]["store.bytes"] if bucket["first"]["top"] else None
        last = bucket["last"]["top"][0]["metrics"]["store.bytes"] if bucket["last"]["top"] else None
        if first is None or last is None:
            continue
        span = ((bucket["until"]["value"] or 0) - (bucket["since"]["value"] or 0)) / 86_400_000
        rows.append(
            {
                "cluster_id": int(bucket["key"][0]),
                "family_key": bucket["key"][1],
                "first_bytes": int(first),
                "last_bytes": int(last),
                "growth_bytes": int(last - first),
                "per_day": (last - first) / span if span >= 1 else None,
                "days": round(span, 1),
            }
        )
    rows.sort(key=lambda r: r["growth_bytes"], reverse=True)
    rows = rows[:TOP_FAMILIES]
    families = {
        (f.cluster_id, f.key): f
        for f in await db.scalars(select(EsFamily).where(EsFamily.key.in_({r["family_key"] for r in rows})))
    }
    projects = {p.id: p.slug for p in await db.scalars(select(Project))}
    clusters = {c.id: c.name for c in await db.scalars(select(Cluster))}
    for row in rows:
        family = families.get((row["cluster_id"], row["family_key"]))
        row["family_id"] = family.id if family and family.deleted_at is None else None
        row["name"] = family.name if family else row["family_key"].split(":", 1)[-1]
        row["project"] = projects.get(family.project_id) if family and family.project_id else None
        row["cluster"] = clusters.get(row["cluster_id"], "?")
    return rows
