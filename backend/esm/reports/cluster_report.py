"""The cluster report: every index of one cluster by system, pattern and index, built from what ES Manager
collected (no call to the cluster), with the project that owns each pattern, the storage per month of data,
the size ES Manager measured over time, and the disk left before the low watermark. The numbers and the
downloaded page come from the same report as the standalone tool (es_index_report.py)."""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from esm.advisor.facts import is_data_node
from esm.db.models import (
    Cluster,
    ClusterState,
    EsDataStream,
    EsFamily,
    EsIndex,
    EsNode,
    EsObject,
    OwnershipRule,
    Project,
)
from esm.i18n import N_, raw
from esm.ingest.ingestor import last_success
from esm.reports import es_index_report as core
from esm.reports.capacity import MIN_HISTORY_DAYS, slope
from esm.reports.naming import Naming, load_naming
from esm.telemetry.store import TelemetryStore

HISTORY_DAYS = 400  # as long as the telemetry store keeps cluster metrics
GROWTH_DAYS = 30  # the measured growth behind the time left until the watermark

NO_TELEMETRY = N_(
    "Set up the telemetry store (Admin → Telemetry store) to measure the cluster's size over time."
)
NOT_MEASURED = N_("The telemetry store did not answer: the measured size is not shown.")
PORTAL_NOTES = (NO_TELEMETRY, NOT_MEASURED)


def _ms(value: datetime | None) -> int:
    return int(value.timestamp() * 1000) if value else 0


async def index_rows(db: AsyncSession, cluster_id: int) -> list[dict[str, Any]]:
    """The cluster's indices in the shape of _cat/indices, with their data stream and their project."""
    families = {
        f.key: f
        for f in await db.scalars(
            select(EsFamily).where(EsFamily.cluster_id == cluster_id, EsFamily.deleted_at.is_(None))
        )
    }
    streams = {
        s.name: s
        for s in await db.scalars(
            select(EsDataStream).where(
                EsDataStream.cluster_id == cluster_id, EsDataStream.deleted_at.is_(None)
            )
        )
    }
    owner_ids = {f.project_id for f in families.values() if f.project_id}
    projects = (
        {p.id: p for p in await db.scalars(select(Project).where(Project.id.in_(owner_ids)))}
        if owner_ids
        else {}
    )
    rows = []
    for ix in await db.scalars(
        select(EsIndex)
        .where(EsIndex.cluster_id == cluster_id, EsIndex.deleted_at.is_(None))
        .order_by(EsIndex.name)
    ):
        family = families.get(ix.family_key or "")
        project = projects.get(family.project_id) if family and family.project_id else None
        if ix.data_stream:
            stream = streams.get(ix.data_stream)
            internal = bool(stream.hidden or stream.system) if stream else False
            internal = internal or ix.data_stream.startswith(".")
        else:
            internal = bool(ix.system or ix.hidden or ix.name.startswith("."))
        rows.append(
            {
                "index": ix.name,
                "data_stream": ix.data_stream,
                "internal": internal,
                "owner": {"id": project.id, "name": project.name, "slug": project.slug} if project else None,
                "health": ix.health,
                "status": ix.status,
                "pri": ix.primaries,
                "rep": ix.replicas,
                "docs_top": ix.top_level_docs,  # without nested documents
                "docs.count": ix.docs_count,
                "store.size": ix.store_bytes or 0,
                "pri.store.size": ix.pri_store_bytes or 0,
                "creation.date": _ms(ix.created_at_es),
            }
        )
    return rows


async def _cluster_raw(db: AsyncSession, cluster: Cluster, state: ClusterState | None) -> dict[str, Any]:
    """Health, data nodes and disk settings as the report reads them from Elasticsearch."""
    health = (state.summary if state else {}).get("health") or {}
    nodes = []
    for node in await db.scalars(
        select(EsNode).where(EsNode.cluster_id == cluster.id, EsNode.left_at.is_(None)).order_by(EsNode.name)
    ):
        stats = node.stats or {}
        total, available = int(stats.get("disk_total") or 0), int(stats.get("disk_available") or 0)
        if not is_data_node(node.roles) or not total:
            continue
        nodes.append(
            {
                "node": node.name,
                "host": node.host or "",
                "ip": node.ip or "",
                "shards": int(stats.get("shards") or 0),
                "indices_bytes": int(stats.get("store") or 0),
                "used_bytes": total - available,
                "avail_bytes": available,
                "total_bytes": total,
            }
        )
    settings = await db.scalar(
        select(EsObject.body).where(
            EsObject.cluster_id == cluster.id,
            EsObject.kind == "cluster_settings",
            EsObject.deleted_at.is_(None),
        )
    )
    return {
        "health": {
            "status": health.get("status") or cluster.health,
            "number_of_nodes": health.get("nodes"),
            "number_of_data_nodes": health.get("data_nodes"),
            "active_primary_shards": health.get("active_primary_shards"),
            "active_shards": health.get("active_shards"),
            "relocating_shards": health.get("relocating_shards"),
            "initializing_shards": health.get("initializing_shards"),
            "unassigned_shards": health.get("unassigned_shards"),
            "active_shards_percent_as_number": health.get("active_shards_percent"),
        },
        "nodes": nodes,
        "settings": core.disk_settings(settings) if settings else None,
        "warnings": [],
    }


async def measured(
    store: TelemetryStore | None, cluster_id: int, now: datetime
) -> tuple[list[dict[str, Any]], tuple[float, str, int] | None, str | None]:
    """The cluster's stored size over time (oldest first), the growth of the last GROWTH_DAYS, and why
    there is none (a note to show)."""
    if store is None:
        return [], None, NO_TELEMETRY
    try:
        data = await store.series(
            "cluster-metrics",
            {"cluster.id": str(cluster_id)},
            [("store.bytes", "max")],
            now - timedelta(days=HISTORY_DAYS),
            now,
        )
    except Exception:
        return [], None, NOT_MEASURED
    points = [
        (t, v)
        for t, v in zip(data["timestamps"], data["series"]["store.bytes"], strict=True)
        if v is not None
    ]
    history = [
        {
            "time": datetime.fromtimestamp(t / 1000, UTC).strftime("%Y-%m-%d %H:%M:%S"),
            "store_bytes": int(v),
            "index_count": None,
        }
        for t, v in points
    ]
    since = _ms(now - timedelta(days=GROWTH_DAYS))
    recent = [(t, v) for t, v in points if t >= since]
    days = (recent[-1][0] - recent[0][0]) / 86_400_000 if len(recent) > 1 else 0.0
    per_day = slope(recent) if days >= MIN_HISTORY_DAYS else None
    return history, ((per_day, "measured", round(days)) if per_day is not None else None), None


async def system_links(db: AsyncSession, systems: list[str]) -> list[dict[str, Any]]:
    """For each system: the project a system rule gives it, else a project of the same name to suggest."""
    projects = list(await db.scalars(select(Project).where(Project.retired_at.is_(None))))
    by_name: dict[str, Project] = {}
    for p in projects:
        for name in (p.slug, *(p.aliases or [])):
            if name:
                by_name.setdefault(name.lower(), p)
    names = {p.id: p.name for p in projects}
    rules = {
        r.pattern.lower(): r
        for r in await db.scalars(
            select(OwnershipRule).where(OwnershipRule.kind == "system", OwnershipRule.cluster_id.is_(None))
        )
    }
    out = []
    for system in systems:
        rule = rules.get(system.lower())
        suggest = by_name.get(system.lower())
        out.append(
            {
                "system": system,
                "rule_id": rule.id if rule else None,
                "rule_project_id": rule.project_id if rule else None,
                "rule_project": names.get(rule.project_id) if rule else None,
                "suggest_project_id": suggest.id if suggest and not rule else None,
                "suggest_project": suggest.name if suggest and not rule else None,
            }
        )
    return out


async def build(
    db: AsyncSession,
    store: TelemetryStore | None,
    cluster: Cluster,
    *,
    portal: str,
    naming: Naming | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    naming = naming or await load_naming(db)
    state = await db.get(ClusterState, cluster.id)
    history, growth, note = await measured(store, cluster.id, now)
    payload = core.build_report(
        await index_rows(db, cluster.id),
        {
            "cluster_name": cluster.name,
            "es_version": cluster.version or "unknown",
            "source": portal,
            "projects": True,
            "history_source": "portal",
            "history_note": note,
        },
        await _cluster_raw(db, cluster, state),
        separators=naming.separators,
        patterns=list(naming.patterns),
        include_system=naming.include_system,
        history=history,
        growth=growth,
        now=now,
        allow_empty=True,
    )
    payload["links"] = await system_links(db, [s["system"] for s in payload["systems"]])
    collected = last_success((state.jobs or {}).get("indices")) if state else None
    payload["collected_at"] = collected.isoformat() if collected else None
    return payload


def page_strings() -> dict[str, str]:
    """The page's texts in the reader's language, for the downloaded page."""
    texts = (*core.PAGE_STRINGS, *core.VALUE_STRINGS, *PORTAL_NOTES, core.TITLE)
    return {text: raw(text) for text in texts}
