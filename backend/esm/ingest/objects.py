"""Configuration objects: templates, lifecycle policies, pipelines, snapshots, users, roles, API keys."""

from typing import Any

from sqlalchemy import select

from esm.catalog import mappings, templates
from esm.catalog.mappings import mapping_hash
from esm.db.models import EsObject
from esm.i18n import N_, T, Text
from esm.ingest.context import IngestContext

LABELS = {
    "index_template": N_("Index template"),
    "component_template": N_("Component template"),
    "legacy_template": N_("Legacy template"),
    "ilm_policy": N_("ILM policy"),
    "ingest_pipeline": N_("Ingest pipeline"),
    "cluster_settings": N_("Cluster settings"),
    "slm_policy": N_("Snapshot policy"),
    "snapshot_repository": N_("Snapshot repository"),
    "user": N_("User"),
    "role": N_("Role"),
    "role_mapping": N_("Role mapping"),
    "api_key": N_("API key"),
}
SECURITY = frozenset({"user", "role", "role_mapping", "api_key"})
# Elasticsearch 9 stamps templates each time they are written: not part of what a template defines.
TEMPLATE_DATES = ("created_date", "created_date_millis", "modified_date", "modified_date_millis")


def definition(kind: str, body: dict[str, Any]) -> dict[str, Any]:
    """The part of an object that defines it (compared and hashed for change detection)."""
    if kind in ("index_template", "component_template"):
        return {k: v for k, v in body.items() if k not in TEMPLATE_DATES}
    return body


def _snapshot_summary(snapshot: dict[str, Any]) -> dict[str, Any]:
    shards = snapshot.get("shards") or {}
    return {
        "snapshot": snapshot.get("snapshot"),
        "state": snapshot.get("state"),
        "start_time": snapshot.get("start_time"),
        "end_time": snapshot.get("end_time"),
        "duration_ms": snapshot.get("duration_in_millis"),
        "indices": len(snapshot.get("indices") or []),
        "failures": len(snapshot.get("failures") or []),
        "shards_failed": shards.get("failed"),
    }


def normalize(
    kind: str, name: str, raw: dict[str, Any], snapshots: dict[str, list[dict[str, Any]]]
) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Split an object into its definition (hashed, diffed) and changing details; flag Elastic built-ins."""
    meta = raw.get("_meta") or raw.get("metadata") or {}
    builtin = name.startswith(".") or bool(meta.get("managed")) or bool(meta.get("_reserved"))
    info: dict[str, Any] = {}
    body = raw
    if kind == "ilm_policy":
        body = raw.get("policy", {})
        builtin = builtin or bool((body.get("_meta") or {}).get("managed"))
        in_use = raw.get("in_use_by") or {}
        info = {
            "version": raw.get("version"),
            "modified_date": raw.get("modified_date"),
            "in_use": {k: len(v) for k, v in in_use.items() if isinstance(v, list)},
        }
    elif kind == "slm_policy":
        body = raw.get("policy", {})
        info = {
            k: raw.get(k)
            for k in ("version", "last_success", "last_failure", "next_execution_millis", "stats")
        }
    elif kind == "snapshot_repository":
        info = {"recent": [_snapshot_summary(s) for s in snapshots.get(name, [])]}
    elif kind == "api_key":
        body = {
            k: raw.get(k)
            for k in (
                "name",
                "username",
                "realm",
                "type",
                "creation",
                "expiration",
                "metadata",
                "role_descriptors",
            )
        }
        builtin = False
    elif kind == "index_template":
        builtin = builtin or bool((raw.get("_meta") or {}).get("managed"))
    if kind in ("index_template", "component_template"):
        info = {k: raw[k] for k in TEMPLATE_DATES if k in raw}
        body = definition(kind, raw)
    return body, info, builtin


def _template_mappings(kind: str, body: dict[str, Any]) -> dict[str, Any] | None:
    """The mappings a template or component template defines (its own, not composed)."""
    if kind in ("index_template", "component_template"):
        return templates.unwrap((body.get("template") or {}).get("mappings"))
    if kind == "legacy_template":
        return templates.unwrap(body.get("mappings"))
    return None


def _changed_keys(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    return sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))


def _settings_changes(old: dict[str, Any], new: dict[str, Any]) -> list[dict[str, Any]]:
    changes = []
    for scope in ("persistent", "transient"):
        before, after = old.get(scope) or {}, new.get(scope) or {}
        for key in sorted(set(before) | set(after)):
            if before.get(key) != after.get(key):
                changes.append(
                    {"scope": scope, "setting": key, "from": before.get(key), "to": after.get(key)}
                )
    return changes


def _display(kind: str, name: str, body: dict[str, Any]) -> str:
    return f"{body.get('name') or '?'} ({name})" if kind == "api_key" else name


async def apply_objects(ctx: IngestContext, item: dict[str, Any]) -> None:
    snapshots = item.get("snapshots", {})
    for kind, objects in item.get("kinds", {}).items():
        label = LABELS.get(kind, kind)
        known = ctx.baseline_done(f"objects:{kind}")
        severity = "warning" if kind in SECURITY else "info"
        existing = {
            row.name: row
            for row in await ctx.db.scalars(
                select(EsObject).where(EsObject.cluster_id == ctx.cluster.id, EsObject.kind == kind)
            )
        }
        builtin_changes = 0
        seen: set[str] = set()
        for name, raw in (objects or {}).items():
            if not isinstance(raw, dict):
                continue
            body, info, builtin = normalize(kind, name, raw, snapshots)
            digest = mapping_hash(body)
            seen.add(name)
            row = existing.get(name)
            display = _display(kind, name, body)
            if row is None or row.deleted_at is not None:
                if row is None:
                    row = EsObject(cluster_id=ctx.cluster.id, kind=kind, name=name, hash=digest, body=body)
                    ctx.db.add(row)
                row.deleted_at = None
                if known:
                    if builtin:
                        builtin_changes += 1
                    else:
                        ctx.event(
                            f"{kind}.created",
                            kind,
                            display,
                            T("{object} {name} created", object=T(label), name=display),
                            severity=severity,
                        )
            elif known and row.hash != digest and mapping_hash(definition(kind, row.body)) != digest:
                if builtin:
                    builtin_changes += 1
                elif kind == "cluster_settings":
                    changes = _settings_changes(row.body, body)
                    keys = ", ".join(c["setting"] for c in changes[:5])
                    ctx.event(
                        "cluster_settings.changed",
                        kind,
                        "cluster",
                        T("Cluster settings changed: {settings}", settings=keys),
                        severity="warning",
                        details={"changes": changes},
                    )
                else:
                    previous = definition(kind, row.body)
                    keys = ", ".join(_changed_keys(previous, body)[:6])
                    summary: Text = T(
                        "{object} {name} updated ({keys})", object=T(label), name=display, keys=keys
                    )
                    details: dict[str, Any] = {"changed": _changed_keys(previous, body)}
                    before, after = _template_mappings(kind, row.body), _template_mappings(kind, body)
                    if before is not None and after is not None:
                        change = mappings.diff(before, after)
                        if not change.empty:  # which fields new indices will get differently
                            summary = T(
                                "{change}: mapping {mapping}", change=summary, mapping=change.summary_msg()
                            )
                            details["mapping"] = change.as_dict()
                    ctx.event(f"{kind}.updated", kind, display, summary, severity=severity, details=details)
            if kind == "snapshot_repository" and known:
                _snapshot_events(ctx, name, row.info or {}, info)
            row.hash = digest
            row.body = body
            row.info = info
            row.builtin = builtin
            meta = body.get("_meta") or body.get("metadata") or {}
            row.managed_by_esm = meta.get("managed_by") == "esm"
            row.last_seen_at = ctx.now
        for name, row in existing.items():
            if name not in seen and row.deleted_at is None:
                row.deleted_at = ctx.now
                if known:
                    if row.builtin:
                        builtin_changes += 1
                    else:
                        display = _display(kind, name, row.body)
                        ctx.event(
                            f"{kind}.deleted",
                            kind,
                            display,
                            T("{object} {name} deleted", object=T(label), name=display),
                            severity="warning",
                        )
        if builtin_changes:
            ctx.event(
                f"{kind}.builtin_changed",
                kind,
                f"{builtin_changes} built-in",
                T(
                    "{count} built-in {objects}(s) changed, usually after an upgrade",
                    count=builtin_changes,
                    objects=label.lower(),
                ),
            )
        ctx.mark_baseline(f"objects:{kind}")


def _snapshot_events(ctx: IngestContext, repository: str, old: dict[str, Any], new: dict[str, Any]) -> None:
    latest = (new.get("recent") or [None])[0]
    before = (old.get("recent") or [None])[0]
    if (
        latest
        and latest.get("snapshot") != (before or {}).get("snapshot")
        and latest.get("state")
        not in (
            "SUCCESS",
            "IN_PROGRESS",
        )
    ):
        ctx.event(
            "snapshot.failed",
            "snapshot",
            latest.get("snapshot") or "?",
            T(
                "Snapshot {snapshot} in {repository} ended {state}",
                snapshot=latest.get("snapshot"),
                repository=repository,
                state=latest.get("state"),
            ),
            severity="warning",
            details=latest,
        )
