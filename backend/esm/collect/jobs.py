"""Collection jobs. Each job reads one aspect of a cluster and returns a plain dict ("item").

Jobs only read and return raw answers; deciding what changed is the ingest side's work. Items are plain
data, so they can also be forwarded to another portal once environment portals are linked.
"""

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from esm.es import api
from esm.es.client import ESClient, ESError

Item = dict[str, Any]
# mapping_version, settings_version, aliases_version, status - what ingest already knows per index uuid
KnownVersions = dict[str, tuple[int | None, int | None, int | None, str | None]]


@dataclass
class JobContext:
    gates: api.Gates = field(default_factory=lambda: api.Gates((0, 0, 0)))
    capabilities: dict[str, Any] = field(default_factory=dict)
    known_versions: KnownVersions = field(default_factory=dict)
    nested_indices: list[str] = field(default_factory=list)
    usage_indices: list[str] = field(default_factory=list)  # newest open indices of each family
    health_status: str | None = None
    reachable: bool = True

    def allowed(self, capability: str) -> bool:
        # Unknown until the first identity run: try, and let a 403 tell us.
        return bool(self.capabilities.get(capability, {}).get("ok", True))


async def identity(es: ESClient, ctx: JobContext) -> Item:
    info = await api.info(es)
    try:
        license_info: dict[str, Any] | None = await api.license_info(es)
    except ESError:
        license_info = None
    return {
        "type": "identity",
        "info": info,
        "license": license_info,
        "nodes": await api.nodes_info(es),
        "capabilities": await api.probe_capabilities(
            es, api.Gates(api.parse_version((info.get("version") or {}).get("number", "")))
        ),
    }


async def health(es: ESClient, ctx: JobContext) -> Item:
    return {
        "type": "health",
        "health": await api.cluster_health(es),
        "pending_tasks": await api.pending_tasks_count(es),
    }


async def nodes(es: ESClient, ctx: JobContext) -> Item:
    return {"type": "nodes", "stats": await api.nodes_stats(es), "allocation": await api.cat_allocation(es)}


async def indices(es: ESClient, ctx: JobContext) -> Item:
    counts: dict[str, int] = {}
    # Cat/stats document counts include hidden nested documents; count real documents where it matters,
    # when the account may (counting reads the index; the read-only role may not).
    for name in ctx.nested_indices[:50] if ctx.capabilities.get("documents", {}).get("ok") else []:
        try:
            counts[name] = await api.count_documents(es, name)
        except ESError:
            continue
    return {
        "type": "indices",
        "cat": await api.cat_indices(es, ctx.gates),
        "stats": await api.index_stats(es, ctx.gates),
        "top_level_counts": counts,
    }


def _needs_refresh(
    meta: dict[str, Any], known: tuple[int | None, int | None, int | None, str | None] | None
) -> bool:
    if known is None:
        return True
    # Aliases are re-read every run anyway, so only mapping/settings/state changes trigger a fetch.
    mapping_version, settings_version, _aliases_version, status = known
    return (
        meta.get("mapping_version") != mapping_version
        or meta.get("settings_version") != settings_version
        or meta.get("state") != status
    )


async def metadata(es: ESClient, ctx: JobContext) -> Item:
    versions = await api.index_versions(es)
    changed = [
        name
        for name, meta in versions.items()
        if _needs_refresh(
            meta, ctx.known_versions.get(meta.get("settings", {}).get("index", {}).get("uuid", ""))
        )
    ]
    item: Item = {
        "type": "metadata",
        "versions": versions,
        "mappings": await api.get_mappings(es, changed) if changed else {},
        "settings": await api.get_settings(es, changed) if changed else {},
        "aliases": await api.cat_aliases(es, ctx.gates),
        # No data streams before 7.9: none to read.
        "data_streams": await api.data_streams(es) if ctx.gates.data_streams else [],
        "data_stream_stats": await api.data_stream_stats(es) if ctx.gates.data_streams else [],
        "ilm": None,
        "dsl": None,
    }
    try:
        item["ilm"] = await api.ilm_explain(es)
    except ESError:
        pass
    if ctx.gates.data_stream_lifecycle:
        try:
            item["dsl"] = await api.data_stream_lifecycle_explain(es)
        except ESError:
            pass
    return item


async def objects(es: ESClient, ctx: JobContext) -> Item:
    kinds: dict[str, dict[str, Any]] = {"cluster_settings": {"cluster": await api.cluster_settings(es)}}
    if ctx.allowed("templates"):
        if ctx.gates.composable_templates:  # 7.8+; older clusters have only the legacy _template
            kinds["index_template"] = await api.index_templates(es)
            kinds["component_template"] = await api.component_templates(es)
        kinds["legacy_template"] = await api.legacy_templates(es)
    if ctx.allowed("ilm"):
        kinds["ilm_policy"] = await api.ilm_policies(es)
    if ctx.allowed("pipelines"):
        kinds["ingest_pipeline"] = await api.ingest_pipelines(es)
    snapshots: dict[str, list[dict[str, Any]]] = {}
    if ctx.allowed("snapshots"):
        kinds["slm_policy"] = await api.slm_policies(es)
        repositories = await api.snapshot_repositories(es)
        kinds["snapshot_repository"] = repositories
        for repository in repositories:
            try:
                snapshots[repository] = await api.recent_snapshots(es, repository, ctx.gates)
            except ESError:
                snapshots[repository] = []
    return {"type": "objects", "kinds": kinds, "snapshots": snapshots}


async def security(es: ESClient, ctx: JobContext) -> Item:
    if not ctx.allowed("security"):
        return {"type": "objects", "kinds": {}, "snapshots": {}}
    keys = await api.security_api_keys(es, ctx.gates)
    return {
        "type": "objects",
        "kinds": {
            "user": await api.security_users(es),
            "role": await api.security_roles(es),
            "role_mapping": await api.security_role_mappings(es),
            "api_key": {key["id"]: key for key in keys},
        },
        "snapshots": {},
    }


async def usage(es: ESClient, ctx: JobContext) -> Item:
    """Which fields searches touch, in the newest indices of each family (since each shard started)."""
    # _field_usage_stats is 7.15+: older clusters have nothing to read (the scan button says so).
    if not ctx.usage_indices or not ctx.allowed("indices") or not ctx.gates.field_usage:
        return {"type": "usage", "indices": {}}
    return {"type": "usage", "indices": await api.field_usage(es, ctx.usage_indices)}


async def shards(es: ESClient, ctx: JobContext) -> Item:
    if ctx.health_status in (None, "green"):
        return {"type": "shards", "unassigned": [], "explain": None}
    unassigned = await api.unassigned_shards(es)
    explain = None
    if unassigned:
        try:
            explain = await api.allocation_explain(es)
        except ESError:
            explain = None
    return {"type": "shards", "unassigned": unassigned[:200], "explain": explain}


async def components(es: ESClient, ctx: JobContext) -> Item:
    """What else works with the cluster (esm.components). Each part on its own: one the account may not
    read, or this version does not have, is noted and the others still count."""
    item: Item = {"type": "components", "errors": {}, "since": COMPONENTS_SINCE}
    parts: list[tuple[str, Callable[[], Awaitable[Any]]]] = [
        ("names", lambda: api.component_names(es, ctx.gates)),
        ("activity", lambda: _activity(es)),
    ]
    if ctx.gates.since((7, 13, 0)):
        parts.insert(0, ("connections", lambda: api.http_clients(es)))
    if ctx.gates.since((8, 11, 0)):
        parts.append(("inference", lambda: api.inference_endpoints(es)))
    if ctx.gates.trained_models:
        parts.append(("models", lambda: api.trained_models(es)))
    for name, read in parts:
        try:
            item[name] = await read()
        except ESError as exc:
            item["errors"][name] = {"status": exc.status, "reason": f"{exc.error_type}: {exc.reason}"[:300]}
    return item


# The Components scan counts which servers sent data in this window.
COMPONENTS_SINCE = "now-1h"


async def _activity(es: ESClient) -> dict[str, Any]:
    patterns = await api.readable(es, api.BEATS_DATA)
    if not patterns:
        raise ESError(
            403, "not_granted", "this account may not read the Beats data (role esm_components_reader)"
        )
    return await api.beats_activity(es, COMPONENTS_SINCE, patterns)


@dataclass(frozen=True)
class Job:
    name: str
    interval: float  # seconds between runs
    first_delay: float  # seconds after start (identity first, metadata after templates are known)
    timeout: float
    run: Callable[[ESClient, JobContext], Awaitable[Item]]


JOBS: tuple[Job, ...] = (
    Job("identity", 600, 0, 60, identity),
    Job("health", 30, 1, 20, health),
    Job("nodes", 60, 2, 30, nodes),
    Job("objects", 900, 3, 120, objects),
    Job("security", 900, 4, 60, security),
    Job("metadata", 600, 6, 300, metadata),
    Job("indices", 300, 9, 120, indices),
    Job("shards", 300, 12, 60, shards),
    Job("usage", 3600, 120, 120, usage),  # after the first metadata run has found the families
    Job("components", 3600, 15, 120, components),
)


async def run_job(job: Job, es: ESClient, ctx: JobContext) -> Item:
    """Run one job and stamp the item with timing (errors are raised to the caller)."""
    started = time.monotonic()
    item = await job.run(es, ctx)
    item["job"] = job.name
    item["collected_at"] = time.time()
    item["duration_ms"] = int((time.monotonic() - started) * 1000)
    return item
