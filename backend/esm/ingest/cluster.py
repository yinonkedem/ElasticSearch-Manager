"""Identity, health, nodes and shards of a cluster."""

from typing import Any

from sqlalchemy import func, select

from esm import components
from esm.db.models import EsNode
from esm.i18n import N_, T
from esm.ingest.context import IngestContext, from_millis

HEALTH_CODE = {"green": 0, "yellow": 1, "red": 2}
HEALTH_SEVERITY = {"red": "critical", "yellow": "warning", "green": "info"}
HEALTH_WORDS = (N_("green"), N_("yellow"), N_("red"))  # in "Health changed from green to yellow"


async def _nodes(ctx: IngestContext) -> dict[str, EsNode]:
    rows = await ctx.db.scalars(select(EsNode).where(EsNode.cluster_id == ctx.cluster.id))
    return {row.node_id: row for row in rows}


async def apply_identity(ctx: IngestContext, item: dict[str, Any]) -> None:
    cluster = ctx.cluster
    info = item["info"]
    version = info.get("version", {}).get("number")
    known = ctx.baseline_done("identity")
    if known and cluster.version and version and cluster.version != version:
        ctx.event(
            "cluster.version_changed",
            "cluster",
            cluster.slug,
            T("Elasticsearch changed from {old} to {new}", old=cluster.version, new=version),
            severity="warning",
            details={"from": cluster.version, "to": version},
        )
    cluster.version = version
    cluster.cluster_uuid = info.get("cluster_uuid")
    cluster.es_cluster_name = info.get("cluster_name")

    lic = item.get("license") or {}
    if lic:
        if known and cluster.license_type and lic.get("type") != cluster.license_type:
            ctx.event(
                "cluster.license_changed",
                "cluster",
                cluster.slug,
                T("License changed from {old} to {new}", old=cluster.license_type, new=lic.get("type")),
                severity="warning",
                details={"from": cluster.license_type, "to": lic.get("type")},
            )
        cluster.license_type = lic.get("type")
        cluster.license_status = lic.get("status")
        cluster.license_expires_at = from_millis(lic.get("expiry_date_in_millis"))
    cluster.capabilities = item.get("capabilities") or {}
    ctx.mark_reachable()

    rows = await _nodes(ctx)
    nodes_known = ctx.baseline_done("nodes")
    seen: set[str] = set()
    for node_id, node in item.get("nodes", {}).items():
        seen.add(node_id)
        row = rows.get(node_id)
        name = node.get("name", node_id)
        if row is None:
            row = EsNode(cluster_id=cluster.id, node_id=node_id, name=name)
            ctx.db.add(row)
            if nodes_known:
                ctx.event(
                    "node.joined",
                    "node",
                    name,
                    T("Node {node} joined the cluster", node=name),
                    details={"host": node.get("host"), "roles": node.get("roles")},
                )
        elif row.left_at is not None:
            row.left_at = None
            if nodes_known:
                ctx.event("node.joined", "node", name, T("Node {node} is back in the cluster", node=name))
        elif nodes_known and row.version and node.get("version") and row.version != node.get("version"):
            ctx.event(
                "node.version_changed",
                "node",
                name,
                T(
                    "Node {node} now runs {new} (was {old})",
                    node=name,
                    new=node.get("version"),
                    old=row.version,
                ),
            )
        row.name = name
        row.host = node.get("host")
        row.ip = node.get("ip")
        row.version = node.get("version")
        row.roles = sorted(node.get("roles", []))
        row.attributes = node.get("attributes", {})
        row.os = (node.get("os") or {}).get("pretty_name")
        row.cpu_count = (node.get("os") or {}).get("available_processors")
        row.jvm_version = (node.get("jvm") or {}).get("version")
        row.heap_max_bytes = ((node.get("jvm") or {}).get("mem") or {}).get("heap_max_in_bytes")
        row.last_seen_at = ctx.now
    for node_id, row in rows.items():
        if node_id not in seen and row.left_at is None:
            row.left_at = ctx.now
            if nodes_known:
                ctx.event(
                    "node.left",
                    "node",
                    row.name,
                    T("Node {node} left the cluster", node=row.name),
                    severity="warning",
                    details={"host": row.host},
                )
    ctx.mark_baseline("identity")
    ctx.mark_baseline("nodes")


async def apply_health(ctx: IngestContext, item: dict[str, Any]) -> None:
    health = item["health"]
    status = health.get("status")
    cluster = ctx.cluster
    if ctx.baseline_done("health") and cluster.health and status and cluster.health != status:
        ctx.event(
            "cluster.health_changed",
            "cluster",
            cluster.slug,
            T("Health changed from {old} to {new}", old=T(cluster.health), new=T(status)),
            severity=HEALTH_SEVERITY.get(status, "info"),
            details={
                "from": cluster.health,
                "to": status,
                "unassigned_shards": health.get("unassigned_shards"),
            },
        )
    cluster.health = status
    ctx.mark_reachable()
    known = await _missing_nodes(ctx, health.get("number_of_nodes"))
    summary = {
        "status": status,
        "nodes": health.get("number_of_nodes"),
        "known_nodes": known,
        "data_nodes": health.get("number_of_data_nodes"),
        "active_primary_shards": health.get("active_primary_shards"),
        "active_shards": health.get("active_shards"),
        "relocating_shards": health.get("relocating_shards"),
        "initializing_shards": health.get("initializing_shards"),
        "unassigned_shards": health.get("unassigned_shards"),
        "delayed_unassigned_shards": health.get("delayed_unassigned_shards"),
        "pending_tasks": item.get("pending_tasks"),
        "active_shards_percent": health.get("active_shards_percent_as_number"),
    }
    ctx.summary("health", summary)
    ctx.mark_baseline("health")
    ctx.metric(
        "cluster-metrics",
        {
            "health": {"code": HEALTH_CODE.get(status or "", 2)},
            "nodes": {"count": summary["nodes"], "data": summary["data_nodes"]},
            "shards": {
                "active": summary["active_shards"],
                "unassigned": summary["unassigned_shards"],
                "relocating": summary["relocating_shards"],
                "initializing": summary["initializing_shards"],
            },
            "tasks": {"pending": summary["pending_tasks"]},
        },
    )


async def _missing_nodes(ctx: IngestContext, answering: Any) -> int:
    """How many nodes the last Nodes scan saw in the cluster. The health check reads only how many answer now
    (no request of its own): when fewer answer, it says so once, and again when they are all back."""
    cluster = ctx.cluster
    known = int(
        await ctx.db.scalar(
            select(func.count())
            .select_from(EsNode)
            .where(EsNode.cluster_id == cluster.id, EsNode.left_at.is_(None))
        )
        or 0
    )
    previous = (ctx.state.summary or {}).get("health") or {}
    if not (ctx.baseline_done("health") and known and isinstance(answering, int)):
        return known
    # Short at the previous check, against the nodes known then (a Nodes scan may have changed them since).
    before, known_before = previous.get("nodes"), previous.get("known_nodes")
    was_short = isinstance(before, int) and isinstance(known_before, int) and before < known_before
    if answering < known and not was_short:
        ctx.event(
            "cluster.nodes_missing",
            "cluster",
            cluster.slug,
            T(
                "{missing} of {known} nodes are not in the cluster: scan Nodes to see which",
                missing=known - answering,
                known=known,
            ),
            severity="critical" if cluster.environment.is_production else "warning",
            details={"answering": answering, "known": known},
        )
    elif answering >= known and was_short:
        ctx.event(
            "cluster.nodes_back",
            "cluster",
            cluster.slug,
            T("All {known} nodes are in the cluster again", known=known),
            details={"answering": answering, "known": known},
        )
    return known


def _node_stats(stats: dict[str, Any], allocation: dict[str, Any]) -> dict[str, Any]:
    jvm = (stats.get("jvm") or {}).get("mem") or {}
    os_ = stats.get("os") or {}
    fs = (stats.get("fs") or {}).get("total") or {}
    pools = stats.get("thread_pool") or {}
    indices = stats.get("indices") or {}
    total, available = fs.get("total_in_bytes"), fs.get("available_in_bytes")
    return {
        "heap_pct": jvm.get("heap_used_percent"),
        "heap_used": jvm.get("heap_used_in_bytes"),
        "cpu_pct": (os_.get("cpu") or {}).get("percent"),
        "load_1m": ((os_.get("cpu") or {}).get("load_average") or {}).get("1m"),
        "mem_pct": (os_.get("mem") or {}).get("used_percent"),
        "disk_total": total,
        "disk_available": available,
        "disk_pct": round(100 * (1 - available / total), 1) if total and available is not None else None,
        "shards": int(allocation.get("shards") or 0),
        "docs": (indices.get("docs") or {}).get("count"),
        "store": (indices.get("store") or {}).get("size_in_bytes"),
        "write_rejected": (pools.get("write") or {}).get("rejected"),
        "write_queue": (pools.get("write") or {}).get("queue"),
        "search_rejected": (pools.get("search") or {}).get("rejected"),
        "search_queue": (pools.get("search") or {}).get("queue"),
        "breakers_tripped": sum((b or {}).get("tripped", 0) for b in (stats.get("breakers") or {}).values()),
        "uptime_ms": (stats.get("jvm") or {}).get("uptime_in_millis"),
    }


def _max(values: list[Any]) -> Any:
    present = [v for v in values if v is not None]
    return max(present) if present else None


async def apply_nodes(ctx: IngestContext, item: dict[str, Any]) -> None:
    allocation = {row.get("node"): row for row in item.get("allocation", [])}
    rows = await _nodes(ctx)
    all_stats = []
    for node_id, stats in item.get("stats", {}).items():
        row = rows.get(node_id)
        if row is None:  # identity has not seen this node yet
            row = EsNode(cluster_id=ctx.cluster.id, node_id=node_id, name=stats.get("name", node_id))
            ctx.db.add(row)
        values = _node_stats(stats, allocation.get(stats.get("name"), {}))
        row.stats = values
        row.last_seen_at = ctx.now
        all_stats.append(values)
        ctx.metric(
            "node-metrics",
            {
                "node": {"id": node_id, "name": row.name},
                "jvm": {"heap_pct": values["heap_pct"]},
                "cpu": {"pct": values["cpu_pct"]},
                "load": {"1m": values["load_1m"]},
                "disk": {"used_pct": values["disk_pct"], "available_bytes": values["disk_available"]},
                "shards": {"count": values["shards"]},
                "thread_pool": {
                    "write_rejected": values["write_rejected"],
                    "search_rejected": values["search_rejected"],
                },
            },
        )
    summary = {
        "count": len(all_stats),
        "heap_pct_max": _max([s["heap_pct"] for s in all_stats]),
        "cpu_pct_max": _max([s["cpu_pct"] for s in all_stats]),
        "load_max": _max([s["load_1m"] for s in all_stats]),
        "disk_pct_max": _max([s["disk_pct"] for s in all_stats]),
        "disk_total": sum(s["disk_total"] or 0 for s in all_stats),
        "disk_available": sum(s["disk_available"] or 0 for s in all_stats),
        "rejections": sum((s["write_rejected"] or 0) + (s["search_rejected"] or 0) for s in all_stats),
    }
    ctx.summary("nodes", summary)
    ctx.mark_reachable()
    ctx.metric(
        "cluster-metrics",
        {
            "jvm": {"heap_pct_max": summary["heap_pct_max"]},
            "cpu": {"pct_max": summary["cpu_pct_max"]},
            "disk": {"used_pct_max": summary["disk_pct_max"], "available_bytes": summary["disk_available"]},
        },
    )


async def apply_shards(ctx: IngestContext, item: dict[str, Any]) -> None:
    unassigned = item.get("unassigned", [])
    ctx.summary(
        "shards",
        {"unassigned": unassigned[:50], "unassigned_count": len(unassigned), "explain": item.get("explain")},
    )


async def apply_components(ctx: IngestContext, item: dict[str, Any]) -> None:
    """What else works with the cluster (esm.components), kept as the cluster's latest picture of it."""
    errors: dict[str, Any] = item.get("errors") or {}
    activity: dict[str, Any] = {"since": item.get("since"), "servers": []}
    if "activity" in item:
        activity["servers"] = components.from_activity(item["activity"])
        activity["ok"] = True
    else:
        activity["ok"] = False
    ctx.summary(
        "components",
        {
            "at": ctx.now.isoformat(),
            "connections": components.connections(item.get("connections") or {}),
            "names": components.from_names(item.get("names") or {}),
            "activity": activity,
            "inference": components.from_inference(item.get("inference") or []),
            "models": components.from_models(item.get("models") or []),
            # What could not be read, and why: {"activity": {"status": 403, "reason": ...}}.
            "errors": errors,
        },
    )
