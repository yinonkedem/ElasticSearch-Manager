"""Resilience: copies, blocks, disk, heap, rejections, snapshots, licenses, versions, and collection."""

from collections import defaultdict
from collections.abc import Iterator
from typing import Any

from esm.advisor.facts import ClusterFacts, user_index
from esm.advisor.rule import CRITICAL, INFO, WARNING, Finding, rule
from esm.advisor.rules.common import age_days, days, listing, request, size
from esm.i18n import N_, Join, Msg, T


@rule(
    "resilience.no_replicas",
    "resilience",
    N_("No replicas"),
    N_("An index without replicas loses data when its node fails, and searches cannot spread over copies."),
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
            title=T(
                "{pattern}: {count} index(es) without a replica",
                pattern=family.name if family else names[0],
                count=len(names),
            ),
            detail=T(
                "{indices}. Set number_of_replicas to 1 in the template and on these indices.",
                indices=listing(sorted(names)),
            ),
            evidence={"indices": sorted(names)},
            fix=request("PUT", f"{','.join(sorted(names)[:20])}/_settings", {"index.number_of_replicas": 1}),
        )


@rule(
    "resilience.single_node",
    "resilience",
    N_("One data node in production"),
    N_(
        "With a single data node there are no replicas: when it fails, the cluster stops and its data may be "
        "lost."
    ),
)
def single_node(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    if facts.production and len(facts.data_nodes) == 1:
        yield Finding(
            rule="resilience.single_node",
            cluster_id=facts.cluster.id,
            object_kind="cluster",
            object_key=facts.cluster.slug,
            severity=WARNING,
            title=T("{cluster}: one data node in production", cluster=facts.cluster.name),
            detail=T(
                "Add at least two more nodes (three master-eligible nodes keep a quorum) and set replicas "
                "to 1."
            ),
        )


@rule(
    "resilience.read_only",
    "resilience",
    N_("Indices blocked for writes"),
    N_(
        "Elasticsearch blocks writes to every index on a node that passes the flood-stage disk watermark "
        "(95%); a "
        "block set by hand stops writes too. Writers get errors until it is removed."
    ),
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
        title=T(
            "{cluster}: {count} index(es) blocked for writes", cluster=facts.cluster.name, count=len(blocked)
        ),
        detail=Join(
            " ",
            [
                T("{indices}.", indices=listing([n + " (" + ", ".join(b) + ")" for n, b in blocked])),
                T("Free disk space first; recent versions lift the flood-stage block by themselves.")
                if flood
                else "",
            ],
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
    N_("Disk filling up"),
    N_(
        "At 85% a node takes no new shards, at 90% Elasticsearch moves shards away, and at 95% it blocks "
        "writes to "
        "the indices on it."
    ),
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
            title=T(
                "{node}: disk {used:.0f}% used ({free} free)",
                node=node.name,
                used=used,
                free=size(stats.get("disk_available")),
            ),
            detail=T(
                "Delete or shrink old data (see Reports → Capacity for what grows), add disk, or add nodes."
            ),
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
    N_("Heap pressure"),
    N_(
        "A node whose heap stays nearly full spends its time in garbage collection, answers slowly, and "
        "trips "
        "circuit breakers."
    ),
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
            title=T("{node}: heap {used:.0f}% used", node=node.name, used=used),
            detail=T(
                "Check the node's heap chart for a trend. Fewer shards, smaller aggregations or a bigger "
                "heap (up to "
                "about 31 GB) help."
            ),
            evidence={"heap_pct": used},
        )


@rule(
    "resilience.rejections",
    "resilience",
    N_("Rejected writes or searches"),
    N_(
        "When a node's write or search queue is full, Elasticsearch rejects requests (HTTP 429). Clients "
        "must "
        "retry with backoff, or the node needs fewer or bigger bulk requests."
    ),
)
def rejections(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for node in facts.nodes:
        stats = node.stats or {}
        writes, searches = int(stats.get("write_rejected") or 0), int(stats.get("search_rejected") or 0)
        breakers = int(stats.get("breakers_tripped") or 0)
        if not (writes or searches or breakers):
            continue
        uptime = (stats.get("uptime_ms") or 0) / 86_400_000
        rejected: Msg | str = ""
        if writes and searches:
            rejected = T(
                "{writes:,} writes and {searches:,} searches rejected", writes=writes, searches=searches
            )
        elif writes:
            rejected = T("{writes:,} writes rejected", writes=writes)
        elif searches:
            rejected = T("{searches:,} searches rejected", searches=searches)
        tripped = T("circuit breakers tripped {count:,} times", count=breakers) if breakers else ""
        what = Join(", ", [rejected, tripped])
        yield Finding(
            rule="resilience.rejections",
            cluster_id=facts.cluster.id,
            object_kind="node",
            object_key=node.node_id,
            severity=WARNING if writes else INFO,
            title=T("{node}: {what}", node=node.name, what=what),
            detail=T(
                "Counted since the node started ({time} ago). Check the node's thread pools.",
                time=days(uptime),
            ),
            evidence={"write_rejected": writes, "search_rejected": searches, "breakers_tripped": breakers},
            fix=request("GET", "_cat/thread_pool/write,search?v&h=node_name,name,active,queue,rejected"),
        )


@rule(
    "snapshots.missing",
    "resilience",
    N_("No snapshots"),
    N_(
        "Without snapshots, deleted or corrupted data cannot be restored. A snapshot lifecycle (SLM) policy "
        "takes "
        "them on a schedule and deletes old ones."
    ),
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
        title=(
            T("{cluster}: no snapshot policy", cluster=facts.cluster.name)
            if repos
            else T("{cluster}: no snapshot policy and no repository", cluster=facts.cluster.name)
        ),
        detail=T(
            "Register a repository (shared file system or S3-compatible storage) and a nightly SLM policy."
        ),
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
    N_("Snapshots failing or late"),
    N_(
        "A snapshot policy whose last run failed, or that has not succeeded for more than a day, leaves "
        "recent "
        "data without a copy."
    ),
    stale_hours=26,
)
def snapshots_failing(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for policy in facts.objects.get("slm_policy", []):
        info = policy.info or {}
        success = (info.get("last_success") or {}).get("time")
        failure = (info.get("last_failure") or {}).get("time")
        problem: tuple[Msg, Msg] | None = None  # in the title, in the detail
        severity = WARNING
        if failure and (not success or failure > success):
            details = (info.get("last_failure") or {}).get("details") or ""
            failed = T("its last run failed")
            problem = failed, T("its last run failed: {details}", details=str(details)[:300])
            severity = CRITICAL
        elif success:
            hours = (facts.now.timestamp() * 1000 - success) / 3_600_000
            if hours > values["stale_hours"]:
                late = T("its last successful snapshot is {hours:.0f} hours old", hours=hours)
                problem = late, late
        else:
            created = age_days(policy.first_seen_at, facts.now) or 0
            if created * 24 > values["stale_hours"]:
                problem = T("it has never taken a snapshot"), T("it has never taken a snapshot")
        if not problem:
            continue
        yield Finding(
            rule="snapshots.failing",
            cluster_id=facts.cluster.id,
            object_kind="object",
            object_key=f"slm_policy:{policy.name}",
            severity=severity,
            title=T(
                "{cluster}: snapshot policy {policy} — {problem}",
                cluster=facts.cluster.name,
                policy=policy.name,
                problem=problem[0],
            ),
            detail=T("Policy {policy}: {problem}.", policy=policy.name, problem=problem[1]),
            evidence={"last_success": success, "last_failure": failure},
            fix=request("POST", f"_slm/policy/{policy.name}/_execute"),
        )


@rule(
    "license.expiring",
    "resilience",
    N_("License expiring"),
    N_("When the license expires, security and other paid features stop: clusters may refuse requests."),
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
            T(
                "{cluster}: {license} license expired",
                cluster=facts.cluster.name,
                license=facts.cluster.license_type,
            )
            if left < 0
            else T(
                "{cluster}: {license} license expires in {time}",
                cluster=facts.cluster.name,
                license=facts.cluster.license_type,
                time=days(left),
            )
        ),
        detail=T(
            "Expires {date}. Install the new license (PUT _license) before then.", date=f"{expires:%Y-%m-%d}"
        ),
        evidence={"expires_at": expires.isoformat(), "type": facts.cluster.license_type},
    )


@rule(
    "version.mixed",
    "resilience",
    N_("Nodes on different versions"),
    N_(
        "Nodes on different versions belong in a rolling upgrade only: some features and shard moves wait "
        "until "
        "every node runs the same version."
    ),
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
        title=T("{cluster}: nodes on {count} versions", cluster=facts.cluster.name, count=len(versions)),
        detail=T(
            "{versions}. Finish the upgrade.",
            versions=Join(
                "; ",
                [
                    T("{version}: {nodes}", version=v, nodes=listing(sorted(n), 3))
                    for v, n in sorted(versions.items())
                ],
            ),
        ),
        evidence={"versions": {v: sorted(n) for v, n in versions.items()}},
    )


@rule(
    "version.old",
    "resilience",
    N_("Version out of support"),
    N_(
        "Elastic no longer fixes bugs or security issues in 7.x (end of life January 2026). Upgrade to 8.19, "
        "then 9."
    ),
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
        title=T(
            "{cluster}: Elasticsearch {version} is out of support",
            cluster=facts.cluster.name,
            version=facts.cluster.version,
        ),
        detail=T("Run the Upgrade Assistant in Kibana first: it lists what blocks the upgrade."),
        fix=request("GET", "_migration/deprecations"),
    )


@rule(
    "collection.failing",
    "resilience",
    N_("ES Manager cannot collect"),
    N_(
        "While a cluster cannot be collected, nothing on these pages is current for it, and no change is "
        "recorded."
    ),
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
        title=T("{cluster}: cannot be collected ({status})", cluster=facts.cluster.name, status=status),
        detail=Join(
            " ",
            [
                facts.cluster.status_message or "",
                T("Last collected {when} UTC.", when=f"{since:%Y-%m-%d %H:%M}")
                if since
                else T("Never collected."),
            ],
        ),
        evidence={"status": status},
    )
