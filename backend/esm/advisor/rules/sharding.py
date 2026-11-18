"""Shards: too many small ones, too big ones, too many per node, uneven spread, and cluster health."""

from collections.abc import Iterator
from typing import Any

from esm.advisor.facts import ClusterFacts, user_index
from esm.advisor.rule import CRITICAL, INFO, WARNING, Finding, rule
from esm.advisor.rules.common import GB, listing, newest, request, requests, size


def _pattern(facts: ClusterFacts, key: str) -> tuple[str, str | None]:
    family = facts.family(key)
    return (family.name if family else key.split(":", 1)[-1]), (family.template if family else None)


@rule(
    "shards.small",
    "sharding",
    "Too many shards for the data",
    "Every shard costs heap, file handles and cluster state, whatever its size. Indices of a few GB need one "
    "primary shard; aim for 10-50 GB per shard.",
    small_gb=1.0,
    warn_primaries=5,
)
def small_shards(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for key, members in facts.family_indices().items():
        family = facts.family(key)
        if family is None or family.hidden:
            continue
        writing = newest(members) if family.kind in ("data_stream", "rollover") else None
        small = [
            i
            for i in members
            if user_index(i)
            and (i.primaries or 0) >= 2
            and i is not writing  # the index being written to may still grow
            and (i.pri_store_bytes or 0) / (i.primaries or 1) < values["small_gb"] * GB
        ]
        if not small:
            continue
        worst = max(small, key=lambda i: i.primaries or 0)
        name, template = _pattern(facts, key)
        primaries = worst.primaries or 0
        if len(small) == 1:
            title = f"{worst.name}: {primaries} primary shards for {size(worst.pri_store_bytes)}"
        else:
            title = f"{name}: {len(small)} indices with up to {primaries} primary shards for a few MB each"
        fix_parts = []
        if template:
            fix_parts.append(
                "# New indices: one primary shard in the template (edit the template you use)\n"
                + request("GET", f"_index_template/{template}")
            )
        fix_parts.append(
            "# This index: shrink it to one shard (it must be read-only, with a copy of every shard on one "
            "node)\n"
            + requests(
                request("PUT", f"{worst.name}/_settings", {"index.blocks.write": True}),
                request(
                    "POST",
                    f"{worst.name}/_shrink/{worst.name}-shrunk",
                    {"settings": {"index.number_of_shards": 1, "index.blocks.write": None}},
                ),
            )
        )
        yield Finding(
            rule="shards.small",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=key,
            family_key=key,
            project_id=family.project_id,
            severity=WARNING if primaries >= values["warn_primaries"] else INFO,
            title=title,
            detail=(
                f"{listing([i.name for i in small])} {'has' if len(small) == 1 else 'have'} more than one "
                "primary "
                f"shard but less than {values['small_gb']:g} GB per shard. Fewer shards use less memory and "
                "make "
                "searches faster."
            ),
            evidence={
                "indices": [i.name for i in small],
                "primaries": primaries,
                "bytes": worst.pri_store_bytes,
            },
            fix=requests(*fix_parts),
            fix_note="After the shrink, point aliases or clients at the new index and delete the old one.",
        )


@rule(
    "shards.large",
    "sharding",
    "Shards too big",
    "Very big shards recover and relocate slowly and make a node's failure costly. Keep primaries under 50 "
    "GB "
    "and 200 million documents: roll over sooner, or split.",
    max_gb=50.0,
    max_docs=200_000_000,
)
def large_shards(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for key, members in facts.family_indices().items():
        family = facts.family(key)
        big = []
        for index in members:
            if not user_index(index) or not index.primaries:
                continue
            per_shard = (index.pri_store_bytes or 0) / index.primaries
            docs = (index.top_level_docs or index.docs_count or 0) / index.primaries
            if per_shard > values["max_gb"] * GB or docs > values["max_docs"]:
                big.append((index, per_shard, docs))
        if not big:
            continue
        index, per_shard, docs = max(big, key=lambda b: b[1])
        name, _template = _pattern(facts, key)
        yield Finding(
            rule="shards.large",
            cluster_id=facts.cluster.id,
            object_kind="family",
            object_key=key,
            family_key=key,
            project_id=family.project_id if family else None,
            severity=WARNING,
            title=f"{name}: primary shards of {size(per_shard)} ({index.name})",
            detail=(
                f"{len(big)} index(es) of {name} have primary shards over {values['max_gb']:g} GB or "
                f"{values['max_docs']:,} documents. Roll over at 50 GB per primary shard "
                "(max_primary_shard_size), or split the index."
            ),
            evidence={
                "indices": [b[0].name for b in big],
                "bytes_per_shard": per_shard,
                "docs_per_shard": docs,
            },
            fix=request(
                "POST",
                f"{index.name}/_split/{index.name}-split",
                {"settings": {"index.number_of_shards": (index.primaries or 1) * 2}},
            ),
            fix_note="A split needs the index to be read-only first (index.blocks.write: true).",
        )


@rule(
    "shards.per_node",
    "sharding",
    "Many shards per node",
    "A node holds at most cluster.max_shards_per_node shards (1,000 by default): when the cluster reaches "
    "the "
    "limit, new indices cannot be created and writes fail.",
    warn_ratio=0.8,
    critical_ratio=0.95,
)
def shards_per_node(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    nodes = len(facts.data_nodes) or 1
    health = facts.summary.get("health") or {}
    shards = int(health.get("active_shards") or 0) + int(health.get("unassigned_shards") or 0)
    limit = facts.max_shards_per_node * nodes
    ratio = shards / limit if limit else 0
    if ratio < values["warn_ratio"]:
        return
    yield Finding(
        rule="shards.per_node",
        cluster_id=facts.cluster.id,
        object_kind="cluster",
        object_key=facts.cluster.slug,
        severity=CRITICAL if ratio >= values["critical_ratio"] else WARNING,
        title=f"{facts.cluster.name}: {shards:,} of {limit:,} shards used ({ratio:.0%})",
        detail=(
            f"{shards:,} shards on {nodes} data node(s), with a limit of {facts.max_shards_per_node:,} per "
            "node. "
            "Delete or shrink small indices, or merge daily indices into data streams that roll over by size."
        ),
        evidence={"shards": shards, "limit": limit},
    )


@rule(
    "shards.imbalance",
    "sharding",
    "Shards spread unevenly",
    "When some data nodes hold many more shards than others, they work harder and fill up first.",
    ratio=1.5,
    min_difference=20,
)
def imbalance(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    counts = {n.name: int((n.stats or {}).get("shards") or 0) for n in facts.data_nodes}
    if len(counts) < 2:
        return
    most = max(counts, key=lambda n: counts[n])
    least = min(counts, key=lambda n: counts[n])
    high, low = counts[most], counts[least]
    if high - low < values["min_difference"] or high < values["ratio"] * max(low, 1):
        return
    yield Finding(
        rule="shards.imbalance",
        cluster_id=facts.cluster.id,
        object_kind="cluster",
        object_key=facts.cluster.slug,
        severity=INFO,
        title=f"{facts.cluster.name}: {most} holds {high} shards, {least} holds {low}",
        detail=(
            "Check allocation filters and awareness attributes, and whether some nodes are excluded "
            "(cluster.routing.allocation.exclude)."
        ),
        evidence={"shards_per_node": counts},
        fix=request("GET", "_cat/allocation?v&s=shards:desc"),
    )


@rule(
    "cluster.health",
    "resilience",
    "Cluster not green",
    "Yellow: some replica shards are not assigned, so a node failure can lose data. Red: some primary shards "
    "are missing and their data cannot be searched or written.",
)
def health(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    status = facts.cluster.health
    if status not in ("yellow", "red"):
        return
    shards = facts.summary.get("shards") or {}
    unassigned = shards.get("unassigned") or []
    names = sorted({str(s.get("index")) for s in unassigned if isinstance(s, dict) and s.get("index")})
    explain = shards.get("explain") or {}
    reason = (explain.get("allocate_explanation") or "") if isinstance(explain, dict) else ""
    count = int((facts.summary.get("health") or {}).get("unassigned_shards") or len(unassigned))
    yield Finding(
        rule="cluster.health",
        cluster_id=facts.cluster.id,
        object_kind="cluster",
        object_key=facts.cluster.slug,
        severity=CRITICAL if status == "red" else WARNING,
        title=f"{facts.cluster.name} is {status}: {count} unassigned shard(s)",
        detail=(
            (f"Unassigned shards of {listing(names)}. " if names else "")
            + (f"Elasticsearch says: {reason}" if reason else "")
        ).strip()
        or "Some shards are not assigned.",
        evidence={"unassigned": count, "indices": names},
        fix=request("GET", "_cluster/allocation/explain"),
        fix_note=(
            "On a single-node cluster replicas can never be assigned: set number_of_replicas to 0 there, or "
            "add a "
            "node."
            if len(facts.data_nodes) == 1
            else None
        ),
    )
