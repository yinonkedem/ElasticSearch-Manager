"""Nodes: a node that is not in the cluster, shard allocation left switched off, and a busy CPU.

Like every rule, these read only what the scans stored: the nodes the last Nodes scan saw (and the ones it
saw leave), how many nodes the health check counted, and the cluster settings of the last Templates and
settings scan.
"""

from collections.abc import Iterator
from typing import Any

from esm.advisor.facts import ClusterFacts
from esm.advisor.rule import CRITICAL, WARNING, Finding, rule
from esm.advisor.rules.common import commented, request, requests
from esm.i18n import N_, T

LIMITED = ("none", "primaries", "new_primaries")
ALLOCATION = "cluster.routing.allocation.enable"
NODES = "_cat/nodes?v&h=name,ip,node.role,master,heap.percent,cpu,load_1m,uptime"


@rule(
    "nodes.missing",
    "resilience",
    N_("Node not in the cluster"),
    N_(
        "A node that left the cluster (its service stopped, its server is down, or the network cut it off) "
        "takes its shards with it: replicas are rebuilt on the other nodes, and with no replica the data is "
        "missing until it is back."
    ),
)
def missing(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    severity = CRITICAL if facts.production else WARNING
    for node in facts.left_nodes:
        when = f"{node.left_at:%Y-%m-%d %H:%M}" if node.left_at else "?"
        yield Finding(
            rule="nodes.missing",
            cluster_id=facts.cluster.id,
            object_kind="node",
            object_key=node.node_id,
            severity=severity,
            title=T(
                "{cluster}: node {node} is not in the cluster", cluster=facts.cluster.name, node=node.name
            ),
            detail=T(
                "A Nodes scan saw it leave at {when} UTC. Check the Elasticsearch service on {host}.",
                when=when,
                host=node.host or node.ip or node.name,
            ),
            evidence={
                "node": node.name,
                "host": node.host,
                "ip": node.ip,
                "roles": node.roles,
                "left_at": node.left_at.isoformat() if node.left_at else None,
            },
            fix=request("GET", NODES),
        )
    health = facts.summary.get("health") or {}
    answering, known = health.get("nodes"), health.get("known_nodes")
    if isinstance(answering, int) and isinstance(known, int) and answering < known:
        yield Finding(
            rule="nodes.missing",
            cluster_id=facts.cluster.id,
            object_kind="cluster",
            object_key=facts.cluster.slug,
            severity=severity,
            title=T(
                "{cluster}: {missing} of {known} nodes are not in the cluster",
                cluster=facts.cluster.name,
                missing=known - answering,
                known=known,
            ),
            detail=T(
                "The health check counted {answering} nodes, the last Nodes scan saw {known}. Scan Nodes to "
                "see which ones are missing.",
                answering=answering,
                known=known,
            ),
            evidence={"answering": answering, "known": known},
            fix=request("GET", NODES),
        )


def allocation_setting(facts: ClusterFacts) -> tuple[str, str] | None:
    """(value, scope) of cluster.routing.allocation.enable when it is set; a transient value wins."""
    settings = next(iter(facts.objects.get("cluster_settings", [])), None)
    body = settings.body if settings else {}
    for scope in ("transient", "persistent"):
        value = (body.get(scope) or {}).get(ALLOCATION)
        if value:
            return str(value).lower(), scope
    return None


@rule(
    "cluster.allocation_off",
    "resilience",
    N_("Shard allocation switched off"),
    N_(
        "Before a restart or an upgrade, shard allocation is often limited to primaries (or switched off). "
        "Left that way, replicas (or every shard) stay unassigned and the cluster stays yellow or red."
    ),
)
def allocation_off(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    found = allocation_setting(facts)
    if not found or found[0] not in LIMITED:
        return
    value, scope = found
    yield Finding(
        rule="cluster.allocation_off",
        cluster_id=facts.cluster.id,
        object_kind="cluster",
        object_key=facts.cluster.slug,
        severity=CRITICAL if value == "none" else WARNING,
        title=T("{cluster}: shard allocation is limited to {value}", cluster=facts.cluster.name, value=value),
        detail=T(
            "{setting} is {value} ({scope}). When the restart or upgrade is over, set it back to all (remove "
            "the setting).",
            setting=ALLOCATION,
            value=value,
            scope=scope,
        ),
        evidence={"value": value, "scope": scope},
        fix=request("PUT", "_cluster/settings", {scope: {ALLOCATION: None}}),
    )


@rule(
    "nodes.cpu",
    "resilience",
    N_("Busy CPU"),
    N_(
        "A node whose CPU stays nearly full answers slowly and queues (then rejects) requests. The hot "
        "threads show what it is doing: usually heavy searches, aggregations or merges."
    ),
    pct=90,
)
def cpu(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for node in facts.nodes:
        used = (node.stats or {}).get("cpu_pct")
        if used is None or used < values["pct"]:
            continue
        yield Finding(
            rule="nodes.cpu",
            cluster_id=facts.cluster.id,
            object_kind="node",
            object_key=node.node_id,
            severity=WARNING,
            title=T("{node}: CPU {used:.0f}%", node=node.name, used=used),
            detail=T(
                "Measured at the last Nodes scan. Look at its hot threads and at the searches that run long."
            ),
            evidence={"cpu_pct": used, "load_1m": (node.stats or {}).get("load_1m"), "node": node.name},
            fix=requests(
                request("GET", f"_nodes/{node.name}/hot_threads"),
                commented(
                    T("# Searches running now, longest first; cancel one with POST _tasks/<task id>/_cancel"),
                    request("GET", "_tasks?actions=*search*&detailed&group_by=none"),
                ),
            ),
        )
