"""Indices: ones nobody searches or writes to any more, and ones done being written that can be force merged.

Both come from the counters every Indices scan reads (_stats): an index whose search (write) count did not
grow between scans had no search (write) in between. A counter starts again when a node restarts or a shard
moves, so the quiet time counts from the scans that saw it, never from before.
"""

import re
from collections import defaultdict
from collections.abc import Iterator
from datetime import datetime
from typing import Any

from esm.advisor.facts import ClusterFacts, user_index
from esm.advisor.rule import INFO, WARNING, Finding, rule
from esm.advisor.rules.common import GB, commented, days, listing, request, requests, size
from esm.db.models import EsIndex
from esm.i18n import N_, T

IN_ONE_REQUEST = 50  # index names in one request, so that it stays short


def _user_data(facts: ClusterFacts, index: EsIndex) -> bool:
    """People's indices, with the backing indices of their data streams (hidden by design)."""
    if index.data_stream:
        stream = facts.data_streams.get(index.data_stream)
        return not index.data_stream.startswith(".") and not (stream and (stream.hidden or stream.system))
    return user_index(index)


def _quiet_days(since: datetime | None, index: EsIndex) -> float | None:
    if since is None or index.last_seen_at is None:
        return None
    return max((index.last_seen_at - since).total_seconds() / 86400, 0.0)


def _unused_days(index: EsIndex) -> float | None:
    """Days with neither a search nor a write, up to the last scan; None: not known yet."""
    if index.no_search_since is None or index.no_write_since is None:
        return None
    return _quiet_days(max(index.no_search_since, index.no_write_since), index)


def _groups(facts: ClusterFacts) -> dict[str, list[EsIndex]]:
    """Open user indices by pattern (a data stream, rollover alias, daily indices...); alone if none."""
    grouped: dict[str, list[EsIndex]] = defaultdict(list)
    for index in facts.indices:
        if index.status == "open" and _user_data(facts, index):
            grouped[index.family_key or f"index:{index.name}"].append(index)
    return grouped


def _snapshot_name(pattern: str) -> str:
    """ "orders-*" -> "orders": snapshot names are lowercase, without * , " and the like."""
    return re.sub(r"[^a-z0-9_.-]+", "-", pattern.lower()).strip("-_.") or "indices"


def _names(indices: list[EsIndex]) -> str:
    return ",".join(sorted(i.name for i in indices)[:IN_ONE_REQUEST])


@rule(
    "indices.unused",
    "lifecycle",
    N_("Indices nobody uses"),
    N_(
        "No search and no write for a long time, as far as the scans saw. They still take disk, memory and "
        "shards. Ask their owners, keep a snapshot, then delete or close them. Scan the indices now and "
        "then: the quiet time counts only between scans."
    ),
    days=30,
    warn_gb=100,
)
def unused(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for key, members in _groups(facts).items():
        quiet = [_unused_days(i) for i in members]
        if not members or any(q is None or q < values["days"] for q in quiet):
            continue
        idle = min(q for q in quiet if q is not None)
        since = max(t for i in members for t in (i.no_search_since, i.no_write_since) if t)
        last = min(i.last_seen_at for i in members if i.last_seen_at)
        family = facts.family(key)
        name = family.name if family else members[0].name
        stored = sum(i.store_bytes or 0 for i in members)
        stream = family.name if family and family.kind == "data_stream" else None
        title = (
            T("{index}: no searches or writes for {days}", index=name, days=days(idle))
            if len(members) == 1
            else T(
                "{pattern}: no searches or writes for {days} ({count} indices)",
                pattern=name,
                days=days(idle),
                count=len(members),
            )
        )
        deleting = (
            request("DELETE", f"_data_stream/{stream}") if stream else request("DELETE", _names(members))
        )
        yield Finding(
            rule="indices.unused",
            cluster_id=facts.cluster.id,
            object_kind="family" if family else "index",
            object_key=key,
            family_key=family.key if family else None,
            project_id=family.project_id if family else None,
            severity=WARNING if stored >= values["warn_gb"] * GB else INFO,
            title=title,
            detail=T(
                "{indices}: {size} on disk. The scans saw no search and no write on it from {since} to "
                "{last}. A search over a pattern that includes it (logs-*) counts as use.",
                indices=listing([i.name for i in members]),
                size=size(stored),
                since=since.date().isoformat(),
                last=last.date().isoformat(),
            )
            if len(members) == 1
            else T(
                "{indices}: {size} on disk. The scans saw no search and no write on them from {since} to "
                "{last}. A search over a pattern that includes them (logs-*) counts as use.",
                indices=listing([i.name for i in members]),
                size=size(stored),
                since=since.date().isoformat(),
                last=last.date().isoformat(),
            ),
            evidence={
                "indices": sorted(i.name for i in members),
                "unused_days": round(idle, 1),
                "since": since.isoformat(),
                "bytes": stored,
            },
            fix=requests(
                commented(
                    T("# Who still reads it? Its searches since the last restart of each node:"),
                    request("GET", f"{_names(members)}/_stats/search?filter_path=indices.*.total.search"),
                ),
                commented(
                    T("# Keep a copy first: a snapshot (put your repository's name)"),
                    request(
                        "PUT",
                        f"_snapshot/REPOSITORY/unused-{_snapshot_name(name)}-{last.date().isoformat()}"
                        "?wait_for_completion=true",
                        {"indices": stream or _names(members), "include_global_state": False},
                    ),
                ),
                commented(T("# Then delete it") if len(members) == 1 else T("# Then delete them"), deleting),
                commented(
                    T("# Or close it instead: it keeps its disk but no longer takes memory")
                    if len(members) == 1
                    else T("# Or close them instead: they keep their disk but no longer take memory"),
                    request("POST", f"{stream or _names(members)}/_close"),
                ),
            ),
            fix_note=(
                T("More than {count} indices: the requests name the first {count}.", count=IN_ONE_REQUEST)
                if len(members) > IN_ONE_REQUEST
                else None
            ),
        )


def _write_index(facts: ClusterFacts, index: EsIndex) -> bool:
    stream = facts.data_streams.get(index.data_stream or "")
    if stream and stream.write_index == index.name:
        return True
    return any(a.get("is_write_index") for a in index.aliases or [])


def _merged_by_lifecycle(facts: ClusterFacts, index: EsIndex) -> bool:
    """Its ILM policy force merges it, or the data stream lifecycle does (it merges by itself)."""
    state = index.lifecycle or {}
    if state.get("manager") == "data_stream_lifecycle":
        return True
    name = state.get("policy")
    policy = next((o for o in facts.objects.get("ilm_policy", []) if o.name == name), None) if name else None
    phases = ((policy.body if policy else {}).get("policy") or {}).get("phases") or {}
    return any("forcemerge" in (phase.get("actions") or {}) for phase in phases.values())


def _not_mergeable(index: EsIndex) -> bool:
    settings = index.settings or {}
    return settings.get("index.store.type") == "snapshot" or str(settings.get("index.frozen")) == "true"


@rule(
    "indices.forcemerge",
    "sharding",
    N_("Indices to force merge"),
    N_(
        "Indices no one writes to any more that still have many segments per shard. Merged into one segment, "
        "they take less disk and memory and answer searches faster. Only for indices that will not be "
        "written to again: a merged index that is written to gets slower."
    ),
    quiet_days=2,
    min_segments=2,
    min_gb=0.1,
)
def forcemerge(facts: ClusterFacts, values: dict[str, Any]) -> Iterator[Finding]:
    for key, members in _groups(facts).items():
        found = []
        for index in members:
            quiet = _quiet_days(index.no_write_since, index)
            per_shard = (index.pri_segments or 0) / (index.primaries or 1)
            if (
                quiet is None
                or quiet < values["quiet_days"]
                or per_shard < values["min_segments"]
                or (index.pri_store_bytes or 0) < values["min_gb"] * GB
                or _write_index(facts, index)
                or _merged_by_lifecycle(facts, index)
                or _not_mergeable(index)
            ):
                continue
            found.append((index, per_shard))
        if not found:
            continue
        indices = [i for i, _ in found]
        most = max(per_shard for _, per_shard in found)
        family = facts.family(key)
        name = family.name if family and len(indices) > 1 else indices[0].name
        names = _names(indices)
        title = (
            T("{index}: {segments:.0f} segments per shard, no writes any more", index=name, segments=most)
            if len(indices) == 1
            else T(
                "{pattern}: {count} indices to force merge (up to {segments:.0f} segments per shard)",
                pattern=name,
                count=len(indices),
                segments=most,
            )
        )
        yield Finding(
            rule="indices.forcemerge",
            cluster_id=facts.cluster.id,
            object_kind="family" if family else "index",
            object_key=key,
            family_key=family.key if family else None,
            project_id=family.project_id if family else None,
            severity=INFO,
            title=title,
            detail=T(
                "{indices}: no writes for at least {days}, {size} of primary shards. They are not the index "
                "being written to, and no lifecycle merges them.",
                indices=listing([i.name for i in indices]),
                days=days(min(_quiet_days(i.no_write_since, i) or 0 for i in indices)),
                size=size(sum(i.pri_store_bytes or 0 for i in indices)),
            ),
            evidence={
                "indices": sorted(i.name for i in indices),
                "segments_per_shard": {i.name: round(s, 1) for i, s in found},
            },
            fix=requests(
                commented(
                    T("# Make sure nothing writes to them any more"),
                    request("PUT", f"{names}/_settings", {"index.blocks.write": True}),
                ),
                commented(
                    T("# Merge each shard into one segment (outside busy hours: it uses disk and CPU)"),
                    request("POST", f"{names}/_forcemerge?max_num_segments=1"),
                ),
                commented(T("# Check: one segment per shard"), request("GET", f"_cat/segments/{names}?v")),
            ),
            fix_note=T(
                "A merge needs free disk up to the size of the shard it merges, and may run for hours on big "
                "indices: it goes on even if the request times out. Run it on a few indices at a time."
            ),
        )
