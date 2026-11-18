"""Resilience: copies, blocks, disk, heap, rejections, snapshots, licenses, versions, and collection."""

from collections import defaultdict
from collections.abc import Iterator
from typing import Any

from esm.advisor.facts import ClusterFacts, user_index
from esm.advisor.rule import CRITICAL, INFO, WARNING, Finding, rule
from esm.advisor.rules.common import age_days, days, listing, request, size


@rule(
    "resilience.no_replicas",
    "resilience",
    "No replicas",
    "An index without replicas loses data when its node fails, and searches cannot spread over copies.",
)
def no_replicas(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    if len(facts.data_nodes) < 2:
        return  # a single node can never hold replicas: see resilience.single_node
    alone: dict[str, list[str]] = defaultdict(list)
    for index in facts.indices:
        if user_index(index) and index.replicas == 0 and index.status != "close":
            alone[index.family_key or f"idx:{index.name}"].append(index.name)
    for key, names in alone.items():
        family = facts.family(key)
        yield Finding(
            rule="resilience.no_replicas",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=key,
            family_key=key,
            project_id=family.project_id if family else None,
            severity=WARNING if facts.production else INFO,
            title=f"{family.name if family else names[0]}: {len(names)} index(es) without a replica",
            detail=f"{listing(sorted(names))}. Set number_of_replicas to 1 in the template and on these "
            "indices.",
            evidence={"indices": sorted(names)},
            fix=request("PUT", f"{','.join(sorted(names)[:20])}/_settings", {"index.number_of_replicas": 1}),
        )


@rule(
    "resilience.single_node",
    "resilience",
    "One data node in production",
    "With a single data node there are no replicas: when it fails, the cluster stops and its data may be "
    "lost.",
)
def single_node(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    if facts.production and len(facts.data_nodes) == 1:
        yield Finding(
            rule="resilience.single_node",
            cluster_id=facts.cluster.id,
            object_kind="cluster",
            object_key=facts.cluster.slug,
            severity=WARNING,
            title=f"{facts.cluster.name}: one data node in production",
            detail="Add at least two more nodes (three master-eligible nodes keep a quorum) and set replicas "
            "to 1.",
        )


@rule(
    "resilience.read_only",
    "resilience",
    "Indices blocked for writes",
    "Elasticsearch blocks writes to every index on a node that passes the flood-stage disk watermark (95%); "
    "a "
    "block set by hand stops writes too. Writers get errors until it is removed.",
)
def read_only(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    blocked = []
    for index in facts.indices:
        blocks = ((index.settings or {}).get("index") or {}).get("blocks") or {}
        found = [name for name, on in blocks.items() if str(on).lower() == "true" and name != "read"]
        if found and user_index(index):
            blocked.append((index.name, found))
    if not blocked:
        return
    flood = any("read_only_allow_delete" in found for _, found in blocked)
    yield Finding(
        rule="resilience.read_only",
        cluster_id=facts.cluster.id,
        object_kind="cluster",
        object_key=facts.cluster.slug,
        severity=CRITICAL if flood else WARNING,
        title=f"{facts.cluster.name}: {len(blocked)} index(es) blocked for writes",
        detail=f"{listing([n + ' (' + ', '.join(b) + ')' for n, b in blocked])}."
        + (
            " Free disk space first; recent versions lift the flood-stage block by themselves."
            if flood
            else ""
        ),
        evidence={"indices": {n: b for n, b in blocked}},
        fix=request(
            "PUT",
            f"{','.join(n for n, _ in blocked[:20])}/_settings",
            {"index.blocks.read_only_allow_delete": None, "index.blocks.write": None},
        ),
    )


@rule(
    "resilience.disk",
    "resilience",
    "Disk filling up",
    "At 85% a node takes no new shards, at 90% Elasticsearch moves shards away, and at 95% it blocks writes "
    "to "
    "the indices on it.",
    low_pct=85,
    high_pct=90,
)
def disk(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for node in facts.data_nodes:
        stats = node.stats or {}
        used = stats.get("disk_pct")
        if used is None or used < values["low_pct"]:
            continue
        yield Finding(
            rule="resilience.disk",
            cluster_id=facts.cluster.id,
            object_kind="node",
            object_key=node.node_id,
            severity=CRITICAL if used >= values["high_pct"] else WARNING,
            title=f"{node.name}: disk {used:.0f}% used ({size(stats.get('disk_available'))} free)",
            detail="Delete or shrink old data (see Reports → Capacity for what grows), add disk, or add "
            "nodes.",
            evidence={
                "used_pct": used,
                "available": stats.get("disk_available"),
                "total": stats.get("disk_total"),
            },
            fix=request("GET", "_cat/allocation?v&s=disk.percent:desc"),
        )


@rule(
    "resilience.heap",
    "resilience",
    "Heap pressure",
    "A node whose heap stays nearly full spends its time in garbage collection, answers slowly, and trips "
    "circuit breakers.",
    pct=90,
)
def heap(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for node in facts.nodes:
        used = (node.stats or {}).get("heap_pct")
        if used is None or used < values["pct"]:
            continue
        yield Finding(
            rule="resilience.heap",
            cluster_id=facts.cluster.id,
            object_kind="node",
            object_key=node.node_id,
            severity=WARNING,
            title=f"{node.name}: heap {used:.0f}% used",
            detail="Check the node's heap chart for a trend. Fewer shards, smaller aggregations or a bigger "
            "heap "
            "(up to about 31 GB) help.",
            evidence={"heap_pct": used},
        )


@rule(
    "resilience.rejections",
    "resilience",
    "Rejected writes or searches",
    "When a node's write or search queue is full, Elasticsearch rejects requests (HTTP 429). Clients must "
    "retry with backoff, or the node needs fewer or bigger bulk requests.",
)
def rejections(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for node in facts.nodes:
        stats = node.stats or {}
        writes, searches = int(stats.get("write_rejected") or 0), int(stats.get("search_rejected") or 0)
        breakers = int(stats.get("breakers_tripped") or 0)
        if not (writes or searches or breakers):
            continue
        uptime = (stats.get("uptime_ms") or 0) / 86_400_000
        parts = [f"{writes:,} writes" if writes else "", f"{searches:,} searches" if searches else ""]
        rejected = " and ".join(p for p in parts if p)
        what = f"{rejected} rejected" if rejected else ""
        if breakers:
            what += (", " if what else "") + f"circuit breakers tripped {breakers:,} times"
        yield Finding(
            rule="resilience.rejections",
            cluster_id=facts.cluster.id,
            object_kind="node",
            object_key=node.node_id,
            severity=WARNING if writes else INFO,
            title=f"{node.name}: {what}",
            detail=f"Counted since the node started ({days(uptime)} ago). Check the node's thread pools.",
            evidence={"write_rejected": writes, "search_rejected": searches, "breakers_tripped": breakers},
            fix=request("GET", "_cat/thread_pool/write,search?v&h=node_name,name,active,queue,rejected"),
        )


@rule(
    "snapshots.missing",
    "resilience",
    "No snapshots",
    "Without snapshots, deleted or corrupted data cannot be restored. A snapshot lifecycle (SLM) policy "
    "takes "
    "them on a schedule and deletes old ones.",
)
def snapshots_missing(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    if not facts.production or facts.objects.get("slm_policy"):
        return
    repos = facts.objects.get("snapshot_repository", [])
    yield Finding(
        rule="snapshots.missing",
        cluster_id=facts.cluster.id,
        object_kind="cluster",
        object_key=facts.cluster.slug,
        severity=WARNING,
        title=f"{facts.cluster.name}: no snapshot policy" + ("" if repos else " and no repository"),
        detail="Register a repository (shared file system or S3-compatible storage) and a nightly SLM "
        "policy.",
        fix=request(
            "PUT",
            "_slm/policy/nightly",
            {
                "schedule": "0 30 1 * * ?",
                "name": "<nightly-{now/d}>",
                "repository": repos[0].name if repos else "<repository>",
                "config": {"indices": ["*"], "include_global_state": True},
                "retention": {"expire_after": "30d", "min_count": 5, "max_count": 50},
            },
        ),
    )


@rule(
    "snapshots.failing",
    "resilience",
    "Snapshots failing or late",
    "A snapshot policy whose last run failed, or that has not succeeded for more than a day, leaves recent "
    "data "
    "without a copy.",
    stale_hours=26,
)
def snapshots_failing(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for policy in facts.objects.get("slm_policy", []):
        info = policy.info or {}
        success = (info.get("last_success") or {}).get("time")
        failure = (info.get("last_failure") or {}).get("time")
        problem = None
        severity = WARNING
        if failure and (not success or failure > success):
            details = (info.get("last_failure") or {}).get("details") or ""
            problem, severity = f"its last run failed: {str(details)[:300]}", CRITICAL
        elif success:
            hours = (facts.now.timestamp() * 1000 - success) / 3_600_000
            if hours > values["stale_hours"]:
                problem = f"its last successful snapshot is {hours:.0f} hours old"
        else:
            created = age_days(policy.first_seen_at, facts.now) or 0
            if created * 24 > values["stale_hours"]:
                problem = "it has never taken a snapshot"
        if not problem:
            continue
        yield Finding(
            rule="snapshots.failing",
            cluster_id=facts.cluster.id,
            object_kind="object",
            object_key=f"slm_policy:{policy.name}",
            severity=severity,
            title=f"{facts.cluster.name}: snapshot policy {policy.name} — {problem.split(':')[0]}",
            detail=f"Policy {policy.name}: {problem}.",
            evidence={"last_success": success, "last_failure": failure},
            fix=request("POST", f"_slm/policy/{policy.name}/_execute"),
        )


@rule(
    "license.expiring",
    "resilience",
    "License expiring",
    "When the license expires, security and other paid features stop: clusters may refuse requests.",
    warn_days=30,
    critical_days=7,
)
def license_expiring(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    expires = facts.cluster.license_expires_at
    if not expires or (facts.cluster.license_type or "") == "basic":
        return
    left = (expires - facts.now).total_seconds() / 86400
    if left > values["warn_days"]:
        return
    yield Finding(
        rule="license.expiring",
        cluster_id=facts.cluster.id,
        object_kind="cluster",
        object_key=facts.cluster.slug,
        severity=CRITICAL if left <= values["critical_days"] else WARNING,
        title=(
            f"{facts.cluster.name}: {facts.cluster.license_type} license expired"
            if left < 0
            else f"{facts.cluster.name}: {facts.cluster.license_type} license expires in {days(left)}"
        ),
        detail=f"Expires {expires:%Y-%m-%d}. Install the new license (PUT _license) before then.",
        evidence={"expires_at": expires.isoformat(), "type": facts.cluster.license_type},
    )


@rule(
    "version.mixed",
    "resilience",
    "Nodes on different versions",
    "Nodes on different versions belong in a rolling upgrade only: some features and shard moves wait until "
    "every node runs the same version.",
)
def mixed_versions(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    versions: dict[str, list[str]] = defaultdict(list)
    for node in facts.nodes:
        versions[node.version or "?"].append(node.name)
    if len(versions) < 2:
        return
    yield Finding(
        rule="version.mixed",
        cluster_id=facts.cluster.id,
        object_kind="cluster",
        object_key=facts.cluster.slug,
        severity=WARNING,
        title=f"{facts.cluster.name}: nodes on {len(versions)} versions",
        detail="; ".join(f"{v}: {listing(sorted(n), 3)}" for v, n in sorted(versions.items()))
        + ". Finish the upgrade.",
        evidence={"versions": {v: sorted(n) for v, n in versions.items()}},
    )


@rule(
    "version.old",
    "resilience",
    "Version out of support",
    "Elastic no longer fixes bugs or security issues in 7.x (end of life January 2026). Upgrade to 8.19, "
    "then 9.",
)
def old_version(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    if not facts.cluster.version or facts.version >= (8, 0, 0):
        return
    yield Finding(
        rule="version.old",
        cluster_id=facts.cluster.id,
        object_kind="cluster",
        object_key=facts.cluster.slug,
        severity=WARNING,
        title=f"{facts.cluster.name}: Elasticsearch {facts.cluster.version} is out of support",
        detail="Run the Upgrade Assistant in Kibana first: it lists what blocks the upgrade.",
        fix=request("GET", "_migration/deprecations"),
    )


@rule(
    "collection.failing",
    "resilience",
    "ES Manager cannot collect",
    "While a cluster cannot be collected, nothing on these pages is current for it, and no change is "
    "recorded.",
    minutes=10,
)
def collection_failing(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    status = facts.cluster.status
    if status in ("ok", "pending"):
        return
    since = facts.cluster.last_seen_at
    minutes = (facts.now - since).total_seconds() / 60 if since else None
    if minutes is not None and minutes < values["minutes"]:
        return
    yield Finding(
        rule="collection.failing",
        cluster_id=facts.cluster.id,
        object_kind="cluster",
        object_key=facts.cluster.slug,
        severity=CRITICAL,
        title=f"{facts.cluster.name}: cannot be collected ({status})",
        detail=(facts.cluster.status_message or "")
        + (f" Last collected {since:%Y-%m-%d %H:%M} UTC." if since else " Never collected."),
        evidence={"status": status},
    )
