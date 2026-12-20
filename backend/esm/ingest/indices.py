"""Indices, data streams, mappings, lifecycle and families."""

import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from esm import ownership
from esm.catalog import families, inventory, mappings, templates
from esm.catalog.classify import content_profile, parse_data_stream_name
from esm.catalog.mappings import Field
from esm.db.models import (
    EsDataStream,
    EsFamily,
    EsIndex,
    EsObject,
    FamilyMappingVersion,
    MappingBlob,
    MappingField,
)
from esm.i18n import T
from esm.ingest.context import IngestContext, from_millis, to_int

# name -> effective mapping of that index template (None when the template is unknown)
TemplateLookup = Callable[[str], dict[str, Any] | None]


@dataclass
class MetaSources:
    """Projects named in _meta, by data stream and by index template (for ownership)."""

    streams: dict[str, str | None] = field(default_factory=dict)
    templates: dict[str, str | None] = field(default_factory=dict)


BACKING_INDEX = re.compile(r"^\.ds-(?P<stream>.+)-\d{4}\.\d{2}\.\d{2}-\d{6}$")
# Settings that change by themselves (lifecycle bookkeeping); not reported as changes.
QUIET_SETTINGS = frozenset(
    {
        "index.version.created",
        "index.creation_date",
        "index.time_series.end_time",
        "index.routing.allocation.include._tier_preference",
    }
)
DEFAULT_FIELDS_LIMIT = 1000


def _is_backing(name: str) -> bool:
    return bool(BACKING_INDEX.match(name))


async def _all_indices(ctx: IngestContext) -> dict[str, EsIndex]:
    """Every row of the cluster by uuid, including soft-deleted ones (an index may reappear)."""
    rows = await ctx.db.scalars(select(EsIndex).where(EsIndex.cluster_id == ctx.cluster.id))
    return {row.uuid: row for row in rows}


def _rate(new: Any, old: Any, seconds: float) -> float | None:
    if new is None or old is None or new < old or seconds <= 0:
        return None
    return round(float(new - old) / seconds, 3)


def quiet_since(
    new: Any, old: Any, since: datetime | None, previous: float | None, now: datetime
) -> datetime | None:
    """Since when a counter (searches, writes) has not grown, as far as two scans can tell.

    Grown, or counted down (a node restarted or a shard moved: what happened in between is unknown): from
    now. The same as at the scan before: since then, or since that scan. Closed (no counter): unchanged.
    """
    if new is None:
        return since
    if old is None or new != old:
        return now
    if since is not None:
        return since
    return datetime.fromtimestamp(previous, UTC) if previous else now


# ---------------------------------------------------------------- sizes, documents and rates (every 5 min)
async def apply_indices(ctx: IngestContext, item: dict[str, Any]) -> None:
    every = await _all_indices(ctx)
    rows = {uuid: row for uuid, row in every.items() if row.deleted_at is None}
    stats = {v.get("uuid"): v for v in (item.get("stats", {}).get("indices") or {}).values()}
    collected = float(item.get("collected_at") or ctx.now.timestamp())
    top_level = item.get("top_level_counts", {})
    known = ctx.baseline_done("indices")
    seen: set[str] = set()

    for cat in item.get("cat", []):
        uuid, name = cat.get("uuid"), cat.get("index")
        if not uuid or not name:
            continue
        seen.add(uuid)
        row = rows.get(uuid)
        if row is None and uuid in every:  # same index (same uuid) visible again: not a new index
            row = every[uuid]
            row.deleted_at = None
            rows[uuid] = row
        elif row is None:
            row = EsIndex(cluster_id=ctx.cluster.id, uuid=uuid, name=name)
            ctx.db.add(row)
            rows[uuid] = row
            if known and not _is_backing(name) and not name.startswith("."):
                ctx.event(
                    "index.created",
                    "index",
                    name,
                    T("Index {index} created", index=name),
                    details={"primaries": to_int(cat.get("pri")), "replicas": to_int(cat.get("rep"))},
                )
        elif known and row.status and cat.get("status") and cat.get("status") != row.status:
            closed = cat.get("status") == "close"
            ctx.event(
                "index.closed" if closed else "index.opened",
                "index",
                name,
                f"Index {name} {'closed' if closed else 'opened'}",
                severity="warning" if closed else "info",
                family_key=row.family_key,
            )
        row.name = name
        row.health = cat.get("health")
        row.status = cat.get("status")
        row.primaries = to_int(cat.get("pri"))
        row.replicas = to_int(cat.get("rep"))
        row.docs_count = to_int(cat.get("docs.count"))
        row.docs_deleted = to_int(cat.get("docs.deleted"))
        row.store_bytes = to_int(cat.get("store.size"))
        row.pri_store_bytes = to_int(cat.get("pri.store.size"))
        row.created_at_es = from_millis(cat.get("creation.date"))
        row.last_seen_at = ctx.now
        if name in top_level:
            row.top_level_docs = top_level[name]

        s = stats.get(uuid)
        if s:
            indexing_total = ((s.get("primaries") or {}).get("indexing") or {}).get("index_total")
            search = (s.get("total") or {}).get("search") or {}
            query_total, query_ms = search.get("query_total"), search.get("query_time_in_millis")
            previous = row.counters or {}
            seconds = collected - float(previous.get("ts", 0))
            at = datetime.fromtimestamp(collected, UTC)
            then = float(previous["ts"]) if previous.get("ts") else None
            row.no_search_since = quiet_since(
                query_total, previous.get("query_total"), row.no_search_since, then, at
            )
            row.no_write_since = quiet_since(
                indexing_total, previous.get("indexing_total"), row.no_write_since, then, at
            )
            row.pri_segments = to_int(((s.get("primaries") or {}).get("segments") or {}).get("count"))
            if previous and 0 < seconds < 3 * 3600:
                row.indexing_rate = _rate(indexing_total, previous.get("indexing_total"), seconds)
                row.search_rate = _rate(query_total, previous.get("query_total"), seconds)
                queries = (query_total or 0) - (previous.get("query_total") or 0)
                row.query_latency_ms = (
                    round(((query_ms or 0) - (previous.get("query_ms") or 0)) / queries, 2)
                    if queries > 0
                    else None
                )
            row.counters = {
                "ts": collected,
                "indexing_total": indexing_total,
                "query_total": query_total,
                "query_ms": query_ms,
            }

    for uuid, row in rows.items():
        if uuid not in seen:
            row.deleted_at = ctx.now
            if known and not _is_backing(row.name) and not row.name.startswith("."):
                ctx.event(
                    "index.deleted",
                    "index",
                    row.name,
                    T("Index {index} deleted", index=row.name),
                    severity="warning",
                    details={"docs": row.docs_count, "store_bytes": row.store_bytes},
                    family_key=row.family_key,
                )
    ctx.mark_baseline("indices")

    live = [row for row in rows.values() if row.deleted_at is None]
    hidden_streams = set(
        await ctx.db.scalars(
            select(EsDataStream.name).where(
                EsDataStream.cluster_id == ctx.cluster.id, EsDataStream.hidden | EsDataStream.system
            )
        )
    )

    def is_user_data(row: EsIndex) -> bool:
        # Data stream backing indices (.ds-*) are hidden by design but hold the stream's data.
        backing = BACKING_INDEX.match(row.name)
        if backing:
            stream = backing["stream"]
            return not stream.startswith(".") and stream not in hidden_streams
        return not (row.system or row.hidden or row.name.startswith("."))

    user = [row for row in live if is_user_data(row)]
    summary = {
        "count": len(user),
        "total": len(live),
        "closed": sum(1 for row in live if row.status == "close"),
        "docs": sum(row.top_level_docs or row.docs_count or 0 for row in user),
        "store_bytes": sum(row.store_bytes or 0 for row in live),
        "pri_store_bytes": sum(row.pri_store_bytes or 0 for row in live),
        "shards": sum((row.primaries or 0) * (1 + (row.replicas or 0)) for row in live),
        "indexing_rate": round(sum(row.indexing_rate or 0 for row in live), 2),
        "search_rate": round(sum(row.search_rate or 0 for row in live), 2),
    }
    ctx.summary("indices", {**(ctx.state.summary or {}).get("indices", {}), **summary})
    ctx.mark_reachable()
    ctx.metric(
        "cluster-metrics",
        {
            "docs": {"count": summary["docs"]},
            "store": {"bytes": summary["store_bytes"], "primary_bytes": summary["pri_store_bytes"]},
            "indexing": {"rate": summary["indexing_rate"]},
            "search": {"rate": summary["search_rate"]},
        },
    )
    await refresh_families(ctx, live, write_metrics=True)


# ---------------------------------------------------------------- mappings, settings, streams (every 10 min)
async def _store_mapping(ctx: IngestContext, mapping: dict[str, Any]) -> tuple[str, list[Field]]:
    digest = mappings.mapping_hash(mapping)
    fields = mappings.flatten(mapping)
    if digest in ctx.stored_mappings:
        return digest, fields
    ctx.stored_mappings.add(digest)
    # Refresh the stored copy. The row lock this takes also stops housekeeping, which removes mappings no
    # index stored for a while, from deleting this one at the same moment.
    stored = await ctx.db.scalar(
        update(MappingBlob)
        .where(MappingBlob.hash == digest)
        .values(last_stored_at=func.now())
        .returning(MappingBlob.hash)
    )
    if stored is None:
        # Several clusters may store the same mapping at the same moment: ignore the loser's insert.
        await ctx.db.execute(
            insert(MappingBlob)
            .values(hash=digest, body=mapping, field_count=len(fields))
            .on_conflict_do_nothing()
        )
        if fields:
            await ctx.db.execute(
                insert(MappingField).on_conflict_do_nothing(),
                [
                    {"hash": digest, "path": f.path[:512], "type": f.type[:64], "params": f.params}
                    for f in fields
                ],
            )
    return digest, fields


async def _fields_by_hash(ctx: IngestContext, hashes: set[str]) -> dict[str, list[Field]]:
    out: dict[str, list[Field]] = {h: [] for h in hashes}
    if not hashes:
        return out
    rows = await ctx.db.execute(
        select(MappingField.hash, MappingField.path, MappingField.type, MappingField.params).where(
            MappingField.hash.in_(hashes)
        )
    )
    for digest, path, ftype, params in rows:
        out[digest].append(Field(path, ftype, params or {}))
    return out


def _settings_changes(old: dict[str, Any], new: dict[str, Any]) -> list[dict[str, Any]]:
    keys = (set(old) | set(new)) - QUIET_SETTINGS
    return [
        {"setting": k, "from": old.get(k), "to": new.get(k)} for k in sorted(keys) if old.get(k) != new.get(k)
    ]


async def apply_metadata(ctx: IngestContext, item: dict[str, Any]) -> None:
    known = ctx.baseline_done("metadata")
    by_uuid = await _all_indices(ctx)
    membership = inventory.data_stream_membership(item.get("data_streams", []))
    aliases = inventory.aliases_by_index(item.get("aliases", []))

    for name, meta in item.get("versions", {}).items():
        uuid = meta.get("settings", {}).get("index", {}).get("uuid")
        if not uuid:
            continue
        row = by_uuid.get(uuid)
        if meta.get("system") and (row is None or row.deleted_at is not None):
            continue  # Elastic's own system indices (.security-7, ...) are not tracked
        if row is None:  # created since the last sizes run
            row = EsIndex(cluster_id=ctx.cluster.id, uuid=uuid, name=name, status=meta.get("state"))
            ctx.db.add(row)
            by_uuid[uuid] = row
        row.deleted_at = None
        row.name = name
        row.system = bool(meta.get("system"))
        if row.created_at_es is None:  # known before the first sizes run (mapping history is ordered by it)
            row.created_at_es = from_millis(meta.get("settings", {}).get("index", {}).get("creation_date"))
        row.data_stream = membership.get(name)
        if meta.get("state"):
            row.status = meta["state"]
        tracked = row.mapping_version is not None  # we knew this index before this run

        new_aliases = aliases.get(name, [])
        old_names = {a["alias"] for a in row.aliases or []}
        new_names = {a["alias"] for a in new_aliases}
        if known and tracked and old_names != new_names:
            for alias in sorted(new_names - old_names):
                ctx.event(
                    "alias.added",
                    "alias",
                    alias,
                    T("Alias {alias} now points to {index}", alias=alias, index=name),
                    details={"index": name},
                    family_key=row.family_key,
                )
            for alias in sorted(old_names - new_names):
                ctx.event(
                    "alias.removed",
                    "alias",
                    alias,
                    T("Alias {alias} removed from {index}", alias=alias, index=name),
                    details={"index": name},
                    family_key=row.family_key,
                )
        row.aliases = new_aliases

        flat = (item.get("settings", {}).get(name) or {}).get("settings")
        if flat is not None:
            selected = inventory.selected_settings(flat)
            if known and tracked:
                changes = _settings_changes(row.settings or {}, selected)
                if changes:
                    keys = ", ".join(c["setting"].removeprefix("index.") for c in changes[:5])
                    ctx.event(
                        "index.settings_changed",
                        "index",
                        name,
                        T("Settings of {index} changed: {settings}", index=name, settings=keys),
                        details={"changes": changes},
                        family_key=row.family_key,
                    )
            row.settings = selected
            row.hidden = inventory.is_hidden(flat)
            row.index_mode = str(flat.get("index.mode", "standard"))
            row.fields_limit = to_int(flat.get("index.mapping.total_fields.limit")) or DEFAULT_FIELDS_LIMIT

        mapping = (item.get("mappings", {}).get(name) or {}).get("mappings")
        if mapping is not None:
            digest, fields = await _store_mapping(ctx, mapping)
            if digest != row.mapping_hash:
                if known and tracked and row.mapping_hash:
                    old = await ctx.db.get(MappingBlob, row.mapping_hash)
                    change = mappings.diff(old.body if old else None, mapping)
                    if not change.empty:
                        ctx.event(
                            "index.mapping_changed",
                            "index",
                            name,
                            T(
                                "Mapping of {index} changed: {change}",
                                index=name,
                                change=change.summary_msg(),
                            ),
                            severity="warning" if change.retyped or change.removed else "info",
                            details=change.as_dict(),
                            family_key=row.family_key,
                        )
                row.mapping_hash = digest
            row.field_count = len(fields)
            row.has_nested = any(f.type == "nested" for f in fields)
            row.meta_project = ownership.meta_project(mapping.get("_meta"))
        row.mapping_version = meta.get("mapping_version")
        row.settings_version = meta.get("settings_version")
        row.aliases_version = meta.get("aliases_version")

    await _apply_data_streams(ctx, item, known)
    if item.get("ilm") is not None or item.get("dsl") is not None:
        _apply_lifecycle(ctx, list(by_uuid.values()), item.get("ilm") or {}, item.get("dsl") or {}, known)

    rows = [row for row in by_uuid.values() if row.deleted_at is None]
    field_map = await _fields_by_hash(ctx, {row.mapping_hash for row in rows if row.mapping_hash})
    for row in rows:
        parsed = parse_data_stream_name(row.data_stream) if row.data_stream else None
        row.ds_type = parsed.type if parsed else None
        if row.mapping_hash:
            row.content = content_profile(
                field_map.get(row.mapping_hash, []), row.index_mode or "standard", row.ds_type
            )

    objects = await ctx.db.scalars(
        select(EsObject).where(
            EsObject.cluster_id == ctx.cluster.id,
            EsObject.kind.in_(("index_template", "legacy_template", "component_template")),
            EsObject.deleted_at.is_(None),
        )
    )
    composable: dict[str, Any] = {}
    legacy: dict[str, Any] = {}
    components: dict[str, Any] = {}
    for obj in objects:
        {"index_template": composable, "legacy_template": legacy, "component_template": components}[obj.kind][
            obj.name
        ] = obj.body
    resolved: dict[str, dict[str, Any] | None] = {}

    def template_mapping(name: str) -> dict[str, Any] | None:
        if name not in resolved:
            if name in composable:
                resolved[name] = templates.resolve(
                    name, "index_template", composable[name], components
                ).mapping
            elif name in legacy:
                resolved[name] = templates.resolve(name, "legacy_template", legacy[name], {}).mapping
            else:
                resolved[name] = None
        return resolved[name]

    refs = [
        families.IndexRef(
            name=row.name,
            uuid=row.uuid,
            data_stream=row.data_stream,
            aliases=tuple(a["alias"] for a in row.aliases or []),
            hidden=row.hidden,
            system=row.system,
        )
        for row in rows
    ]
    assigned = families.derive(
        refs,
        inventory.template_refs(composable, legacy),
        inventory.data_stream_refs(item.get("data_streams", [])),
    )
    for row in rows:
        row.family_key = assigned[row.uuid].key
    ctx.mark_baseline("metadata")
    meta = MetaSources(
        streams={ds["name"]: ownership.meta_project(ds.get("_meta")) for ds in item.get("data_streams", [])},
        templates={
            **{
                n: ownership.meta_project(templates.unwrap(b.get("mappings")).get("_meta"))
                for n, b in legacy.items()
            },
            **{n: ownership.meta_project(b.get("_meta")) for n, b in composable.items()},
        },
    )
    await refresh_families(
        ctx,
        rows,
        definitions={f.key: f for f in assigned.values()},
        field_map=field_map,
        template_mapping=template_mapping,
        meta=meta,
    )
    await ownership.assign_owners(ctx.db, ctx.cluster.id)


async def _apply_data_streams(ctx: IngestContext, item: dict[str, Any], known: bool) -> None:
    existing = {
        ds.name: ds
        for ds in await ctx.db.scalars(select(EsDataStream).where(EsDataStream.cluster_id == ctx.cluster.id))
    }
    stats = {s.get("data_stream"): s for s in item.get("data_stream_stats", [])}
    seen: set[str] = set()
    for ds in item.get("data_streams", []):
        name = ds["name"]
        seen.add(name)
        row = existing.get(name)
        hidden = bool(ds.get("hidden") or ds.get("system") or name.startswith("."))
        generation = ds.get("generation")
        if row is None or row.deleted_at is not None:
            if row is None:
                row = EsDataStream(cluster_id=ctx.cluster.id, name=name)
                ctx.db.add(row)
            row.deleted_at = None
            if known and not hidden:
                ctx.event(
                    "data_stream.created",
                    "data_stream",
                    name,
                    T("Data stream {name} created", name=name),
                    details={"template": ds.get("template")},
                    family_key=f"ds:{name}",
                )
        elif known and not hidden and row.generation and generation and generation > row.generation:
            ctx.event(
                "data_stream.rollover",
                "data_stream",
                name,
                T(
                    "Data stream {name} rolled over (generation {generation})",
                    name=name,
                    generation=generation,
                ),
                family_key=f"ds:{name}",
            )
        parsed = parse_data_stream_name(name)
        backing = ds.get("indices", [])
        row.ds_type = parsed.type if parsed else None
        row.dataset = parsed.dataset if parsed else None
        row.namespace = parsed.namespace if parsed else None
        row.template = ds.get("template")
        row.ilm_policy = ds.get("ilm_policy")
        row.lifecycle = ds.get("lifecycle")
        row.managed_by = ds.get("next_generation_managed_by")
        row.index_mode = ds.get("index_mode") or (backing[-1].get("index_mode") if backing else None)
        row.generation = generation
        row.backing_count = len(backing)
        row.write_index = backing[-1].get("index_name") if backing else None
        row.health = str(ds.get("status", "")).lower() or None
        row.hidden = bool(ds.get("hidden"))
        row.system = bool(ds.get("system"))
        row.meta = ds.get("_meta")
        stat = stats.get(name, {})
        row.store_bytes = stat.get("store_size_bytes")
        row.max_timestamp = from_millis(stat.get("maximum_timestamp"))
        row.last_seen_at = ctx.now
    for name, row in existing.items():
        if name not in seen and row.deleted_at is None:
            row.deleted_at = ctx.now
            if known and not (row.hidden or row.system or name.startswith(".")):
                ctx.event(
                    "data_stream.deleted",
                    "data_stream",
                    name,
                    T("Data stream {name} deleted", name=name),
                    severity="warning",
                    family_key=f"ds:{name}",
                )


# ILM retries some failed steps automatically: between retries the index is not in step ERROR and the
# error text is gone, yet it is stuck. A retry loop of this length counts as an error.
STUCK_RETRIES = 3


def lifecycle_state(
    explain: dict[str, Any] | None, dsl: dict[str, Any] | None, previous_error: str | None
) -> tuple[dict[str, Any] | None, str | None]:
    """(state, error) of one index from ILM explain or data stream lifecycle explain."""
    if explain:
        state = {
            "manager": "ilm",
            "policy": explain.get("policy"),
            "phase": explain.get("phase"),
            "action": explain.get("action"),
            "step": explain.get("step"),
            "failed_step": explain.get("failed_step"),
        }
        retries = int(explain.get("failed_step_retry_count") or 0)
        retrying = bool(explain.get("is_auto_retryable_error")) and retries >= STUCK_RETRIES
        if explain.get("step") != "ERROR" and not retrying:
            return state, None
        reason = (explain.get("step_info") or {}).get("reason")
        if not reason and previous_error:
            reason = previous_error.split(" (retried ")[0]
        reason = reason or f"step {explain.get('failed_step') or '?'} keeps failing"
        return state, f"{reason} (retried {retries} times)" if retries else reason
    if dsl and dsl.get("managed_by_lifecycle"):
        return {"manager": "data_stream_lifecycle"}, dsl.get("error")
    return None, None


def _apply_lifecycle(
    ctx: IngestContext, rows: list[EsIndex], ilm: dict[str, Any], dsl: dict[str, Any], known: bool
) -> None:
    for row in rows:
        state, error = lifecycle_state(ilm.get(row.name), dsl.get(row.name), row.lifecycle_error)
        if known and error and not row.lifecycle_error:
            ctx.event(
                "index.lifecycle_error",
                "index",
                row.name,
                T("Lifecycle error on {index}: {error}", index=row.name, error=error),
                severity="warning",
                details=state or {},
                family_key=row.family_key,
            )
        elif known and row.lifecycle_error and not error:
            ctx.event(
                "index.lifecycle_recovered",
                "index",
                row.name,
                T("Lifecycle of {index} is healthy again", index=row.name),
                family_key=row.family_key,
            )
        row.lifecycle = state
        row.lifecycle_error = error[:1000] if error else None


# ---------------------------------------------------------------- families
def _dominant(values: list[str | None]) -> str | None:
    present = [v for v in values if v]
    return Counter(present).most_common(1)[0][0] if present else None


async def refresh_families(
    ctx: IngestContext,
    rows: list[EsIndex],
    *,
    definitions: dict[str, families.Family] | None = None,
    field_map: dict[str, list[Field]] | None = None,
    template_mapping: TemplateLookup | None = None,
    meta: MetaSources | None = None,
    write_metrics: bool = False,
) -> None:
    """Recompute every family's totals from its member indices (and record family telemetry).

    With field_map (metadata runs): also type conflicts, drift from the template and mapping history."""
    groups: dict[str, list[EsIndex]] = {}
    for row in rows:
        if row.family_key:
            groups.setdefault(row.family_key, []).append(row)
    existing = {
        fam.key: fam
        for fam in await ctx.db.scalars(select(EsFamily).where(EsFamily.cluster_id == ctx.cluster.id))
    }
    for key, members in groups.items():
        fam = existing.get(key)
        definition = (definitions or {}).get(key)
        if fam is None:
            if definition is None:
                continue  # not classified yet: the metadata run will create it
            fam = EsFamily(
                cluster_id=ctx.cluster.id,
                key=key,
                name=definition.name,
                kind=definition.kind,
                pattern=definition.pattern,
            )
            ctx.db.add(fam)
        if definition:
            fam.name, fam.kind, fam.pattern, fam.template = (
                definition.name,
                definition.kind,
                definition.pattern,
                definition.template,
            )
        newest = max(members, key=lambda r: r.created_at_es.timestamp() if r.created_at_es else 0)
        created = [r.created_at_es for r in members if r.created_at_es]
        hashes = {r.mapping_hash for r in members if r.mapping_hash}
        fam.index_count = len(members)
        fam.docs_count = sum(r.top_level_docs or r.docs_count or 0 for r in members)
        fam.store_bytes = sum(r.store_bytes or 0 for r in members)
        fam.pri_store_bytes = sum(r.pri_store_bytes or 0 for r in members)
        fam.shards = sum((r.primaries or 0) * (1 + (r.replicas or 0)) for r in members)
        fam.index_mode = _dominant([r.index_mode for r in members])
        fam.content = _dominant([r.content for r in members])
        fam.ds_type = _dominant([r.ds_type for r in members])
        fam.newest_index = newest.name
        fam.oldest_created_at = min(created) if created else None
        fam.newest_created_at = max(created) if created else None
        fam.lifecycle_policy = _dominant([(r.lifecycle or {}).get("policy") for r in members])
        fam.lifecycle_errors = sum(1 for r in members if r.lifecycle_error)
        fam.mapping_variants = len(hashes)
        fullest = max(members, key=lambda r: (r.field_count or 0) / (r.fields_limit or DEFAULT_FIELDS_LIMIT))
        fam.max_field_count = fullest.field_count
        fam.fields_limit = fullest.fields_limit
        fam.indexing_rate = round(sum(r.indexing_rate or 0 for r in members), 3)
        fam.search_rate = round(sum(r.search_rate or 0 for r in members), 3)
        fam.hidden = fam.kind == "system"
        if field_map is not None:
            fam.type_conflicts = _conflicts(members, field_map) if len(hashes) > 1 else {}
            fam.drift = _drift(fam.template, newest, field_map, template_mapping)
            fam.meta_project, fam.meta_source = _family_meta(fam, newest, meta)
        fam.updated_at = ctx.now
        fam.deleted_at = None
        if write_metrics and not fam.hidden:
            ctx.metric(
                "family-metrics",
                {
                    "family": {"key": key, "name": fam.name},
                    "docs": {"count": fam.docs_count},
                    "store": {"bytes": fam.store_bytes, "primary_bytes": fam.pri_store_bytes},
                    "indexing": {"rate": fam.indexing_rate},
                    "search": {"rate": fam.search_rate},
                    "indices": {"count": fam.index_count},
                },
            )
    for key, fam in existing.items():
        if key not in groups and fam.deleted_at is None:
            fam.deleted_at = ctx.now
    if field_map is not None:
        await _record_mapping_versions(ctx, groups)


def _family_meta(fam: EsFamily, newest: EsIndex, meta: MetaSources | None) -> tuple[str | None, str | None]:
    """The project the family's _meta names: the newest index's mapping, its data stream, or its template."""
    if newest.meta_project:
        return newest.meta_project, "index mapping"
    if meta and fam.kind == "data_stream" and meta.streams.get(fam.name):
        return meta.streams[fam.name], "data stream"
    if meta and fam.template and meta.templates.get(fam.template):
        return meta.templates[fam.template], "index template"
    return None, None


def _drift(
    template: str | None, newest: EsIndex, field_map: dict[str, list[Field]], lookup: TemplateLookup | None
) -> dict[str, Any] | None:
    """Where the newest index's fields came from, compared with its template (counts only)."""
    mapping = lookup(template) if lookup and template else None
    if mapping is None or not newest.mapping_hash:
        return None
    implicit = templates.implicit_fields(newest.index_mode, newest.data_stream is not None)
    result = templates.compare(field_map.get(newest.mapping_hash, []), mapping, implicit)
    return {**result.summary(), "template": template, "index": newest.name}


# A version still in use is marked seen at most this often (it only decides when old history expires).
VERSION_SEEN_RESOLUTION = timedelta(hours=1)


async def _record_mapping_versions(ctx: IngestContext, groups: dict[str, list[EsIndex]]) -> None:
    """Remember each distinct mapping every family has had: the history outlives the indices."""
    values: list[dict[str, Any]] = []
    for key, members in groups.items():
        holders: dict[str, list[EsIndex]] = {}
        for row in members:
            if row.mapping_hash:
                holders.setdefault(row.mapping_hash, []).append(row)
        for digest, rows in holders.items():
            first = min(rows, key=lambda r: (r.created_at_es is None, r.created_at_es or ctx.now, r.name))
            values.append(
                {
                    "cluster_id": ctx.cluster.id,
                    "family_key": key,
                    "hash": digest,
                    "first_seen_at": ctx.now,
                    "last_seen_at": ctx.now,
                    "first_index": first.name[:300],
                    "first_index_created_at": first.created_at_es,
                }
            )
    for start in range(0, len(values), 1000):
        statement = insert(FamilyMappingVersion).values(values[start : start + 1000])
        await ctx.db.execute(
            statement.on_conflict_do_update(
                index_elements=["cluster_id", "family_key", "hash"],
                set_={"last_seen_at": statement.excluded.last_seen_at},
                where=FamilyMappingVersion.last_seen_at < ctx.now - VERSION_SEEN_RESOLUTION,
            )
        )


def _conflicts(members: list[EsIndex], field_map: dict[str, list[Field]]) -> dict[str, Any]:
    """Fields typed differently across the family: {path: {type: [up to 10 index names]}}."""
    by_hash: dict[str, list[str]] = {}
    for row in members:
        if row.mapping_hash:
            by_hash.setdefault(row.mapping_hash, []).append(row.name)
    types: dict[str, dict[str, list[str]]] = {}
    for digest, names in by_hash.items():
        for f in field_map.get(digest, []):
            if f.is_leaf:
                types.setdefault(f.path, {}).setdefault(f.type, []).extend(names)
    return {
        path: {t: sorted(names)[:10] for t, names in by_type.items()}
        for path, by_type in types.items()
        if len(by_type) > 1
    }
