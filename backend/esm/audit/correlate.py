"""Who made each change in the timeline: its audit event, found among the events ES Manager keeps.

A change is noticed when its cluster is next collected, so the audit event that made it comes a little
earlier: up to LOOKBACK before the change was noticed. Changes to indices, aliases and data streams are
matched by name, security changes by the user, role or key they changed. Templates, policies, pipelines
and settings are not named in audit events: they are matched by action and time, and when several
people did the same thing in that time, all of them are listed.

Once the audit log has been read past a change, the answer is final: found, several candidates, done by
Elasticsearch itself (a rollover), or not in the audit log.
"""

import fnmatch
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from esm import i18n
from esm.audit.describe import describe_doc, object_name
from esm.db.models import ChangeEvent
from esm.telemetry.store import TelemetryStore

log = structlog.get_logger("esm.audit")

# How far back a change may have happened: since the previous collection of what changed (kept with the
# change), else the longest collection interval (15 minutes) plus a margin; never more than MAX_WINDOW.
LOOKBACK = timedelta(minutes=20)
MAX_WINDOW = timedelta(days=7)
AFTER = timedelta(minutes=1)  # clocks of portal and cluster may differ a little
SETTLED = timedelta(minutes=2)  # the audit log must have been read this far past a change
MAX_AGE = timedelta(days=7)
BATCH = 300
CANDIDATES = 100
MAX_LISTED = 5
OPAQUE_ID = "es-manager"  # what ES Manager's own requests carry (X-Opaque-Id)
BACKING_INDEX = re.compile(r"^\.ds-.+-(\d{6})$")


@dataclass(frozen=True)
class Rule:
    actions: tuple[str, ...]
    match: str  # names | change | time
    objects: tuple[str, ...] = ()  # security change objects, for "change"


def _security(kind: str, *actions: str) -> Rule:
    return Rule(tuple(f"cluster:admin/xpack/security/{a}" for a in actions), "change", (kind,))


TEMPLATE_RULES = {
    "index_template": "indices:admin/index_template",
    "legacy_template": "indices:admin/template",
    "component_template": "cluster:admin/component_template",
    "ilm_policy": "cluster:admin/ilm",
    "ingest_pipeline": "cluster:admin/ingest/pipeline",
    "slm_policy": "cluster:admin/slm",
    "snapshot_repository": "cluster:admin/repository",
}
RULES: dict[str, Rule] = {
    "index.created": Rule(("indices:admin/create", "indices:admin/auto_create"), "names"),
    "index.deleted": Rule(("indices:admin/delete", "indices:admin/data_stream/delete"), "names"),
    "index.mapping_changed": Rule(("indices:admin/mapping/put", "indices:admin/mapping/auto_put"), "names"),
    "index.settings_changed": Rule(("indices:admin/settings/update",), "names"),
    "index.closed": Rule(("indices:admin/close",), "names"),
    "index.opened": Rule(("indices:admin/open",), "names"),
    "alias.added": Rule(("indices:admin/aliases", "indices:admin/create"), "names"),
    "alias.removed": Rule(("indices:admin/aliases", "indices:admin/delete"), "names"),
    "data_stream.created": Rule(("indices:admin/data_stream/create", "indices:admin/auto_create"), "names"),
    "data_stream.deleted": Rule(("indices:admin/data_stream/delete",), "names"),
    "data_stream.rollover": Rule(("indices:admin/rollover",), "names"),
    "cluster_settings.changed": Rule(("cluster:admin/settings/update",), "time"),
    "user.created": _security("user", "user/put"),
    "user.updated": Rule(
        tuple(f"cluster:admin/xpack/security/user/{a}" for a in ("put", "change_password", "set_enabled")),
        "change",
        ("user",),
    ),
    "user.deleted": _security("user", "user/delete"),
    "role.created": _security("role", "role/put"),
    "role.updated": _security("role", "role/put"),
    "role.deleted": _security("role", "role/delete"),
    "role_mapping.created": _security("role_mapping", "role_mapping/put"),
    "role_mapping.updated": _security("role_mapping", "role_mapping/put"),
    "role_mapping.deleted": _security("role_mapping", "role_mapping/delete"),
    "api_key.created": _security("apikey", "api_key/create", "api_key/grant"),
    "api_key.updated": _security("apikey", "api_key/update"),
    "api_key.deleted": _security("apikeys", "api_key/invalidate"),
}
for _kind, _prefix in TEMPLATE_RULES.items():
    RULES[f"{_kind}.created"] = RULES[f"{_kind}.updated"] = Rule((f"{_prefix}/put",), "time")
    RULES[f"{_kind}.deleted"] = Rule((f"{_prefix}/delete",), "time")


def names_of(change: ChangeEvent) -> set[str]:
    """What an audit event of this change would name: the index, its alias or data stream."""
    names = {change.object_name}
    if (change.family_key or "").startswith("ds:"):
        names.add(change.family_key.removeprefix("ds:"))  # type: ignore[union-attr]
    if index := (change.details or {}).get("index"):
        names.add(str(index))
    return names


def _key_parts(change: ChangeEvent) -> set[str]:
    """An API key change is shown as "name (id)": either may be what the audit event says."""
    match = re.match(r"^(?P<name>.*) \((?P<id>[^()]+)\)$", change.object_name)
    return {match["name"], match["id"]} if match else {change.object_name}


def _named(event: dict[str, Any], names: set[str]) -> bool:
    for given in event.get("indices") or []:
        if given in names or any(fnmatch.fnmatchcase(n, given) for n in names if "*" in given):
            return True
    return False


def _changed(event: dict[str, Any], change: ChangeEvent, rule: Rule) -> bool:
    detail = event.get("change") or {}
    if detail.get("object") not in rule.objects:
        return False
    wanted = _key_parts(change) if change.object_kind == "api_key" else {change.object_name}
    named = {str(detail.get("name") or "")}
    created = ((detail.get("details") or {}).get("create") or {}).get("apikey") or {}
    if created.get("id"):
        named.add(str(created["id"]))
    for part in str(detail.get("name") or "").split(", "):
        named.add(part)  # invalidated keys: "id1, id2"
    return bool(named & wanted)


def actor_of(event: dict[str, Any], match: str) -> dict[str, Any]:
    principal = event.get("principal") or {}
    origin = event.get("origin") or {}
    return {
        "status": "found",
        "match": match,
        "user": principal.get("name"),
        "key": principal.get("key"),
        "type": principal.get("type"),
        "realm": principal.get("realm"),
        "owner": principal.get("owner"),
        "ip": origin.get("ip"),
        "automatic": bool(event.get("automatic")),
        "via": "ES Manager" if event.get("opaque_id") == OPAQUE_ID else None,
        "at": event.get("@timestamp"),
        "action": event.get("action"),
        "summary": event.get("summary"),  # English; the message below renders in each reader's language
        "summary_msg": describe_doc(event).as_json(),
    }


def actor_out(actor: dict[str, Any] | None) -> dict[str, Any] | None:
    """A change's author as the API shows it: its sentence in the reader's language."""
    if not actor or "summary_msg" not in actor:
        return actor
    shown = {k: v for k, v in actor.items() if k != "summary_msg"}
    shown["summary"] = i18n.render(actor["summary_msg"], fallback=actor.get("summary"))
    return shown


def _by_time(events: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The one principal who did the action in the window, or all of them when there were several."""
    people: dict[str, dict[str, Any]] = {}
    for event in events:
        people.setdefault((event.get("principal") or {}).get("key") or "?", event)
    if len(people) == 1:
        return actor_of(next(iter(people.values())), "time")
    if people:
        names = {(e.get("principal") or {}).get("name") or "?" for e in people.values()}
        return {"status": "ambiguous", "match": "time", "candidates": sorted(names)[:MAX_LISTED]}
    return None


def decide(change: ChangeEvent, rule: Rule, events: list[dict[str, Any]]) -> dict[str, Any]:
    """The actor of one change, from the kept audit events of its time window (newest first)."""
    succeeded = [e for e in events if e.get("outcome") == "success"]
    found: dict[str, Any] | None = None
    if rule.match == "names":
        names = names_of(change)
        found = next((actor_of(e, "name") for e in succeeded if _named(e, names)), None)
        if found is None:
            # Dynamic mapping updates do not name their index: who did that action then.
            found = _by_time([e for e in succeeded if not e.get("indices")])
    elif rule.match == "change":
        found = next((actor_of(e, "name") for e in succeeded if _changed(e, change, rule)), None)
    else:
        # Not named in audit events, unless the REST path was logged with it.
        path_named = [
            e for e in succeeded if object_name((e.get("url") or {}).get("path")) == change.object_name
        ]
        found = actor_of(path_named[0], "name") if path_named else _by_time(succeeded)
    if found:
        return found
    backing = BACKING_INDEX.match(change.object_name)
    if change.kind == "data_stream.rollover" or (
        change.kind == "index.created" and backing and int(backing[1]) > 1
    ):
        # Every backing index after the first comes from a rollover; a person's rollover would have matched.
        return {"status": "automatic", "reason": "rollover"}
    return {"status": "not_found"}


def window_start(change: ChangeEvent) -> datetime:
    """The earliest time the change can have happened."""
    if change.since:
        return max(change.since - AFTER, change.ts - MAX_WINDOW)
    return change.ts - LOOKBACK


def _window_query(cluster_id: int, change: ChangeEvent, rule: Rule) -> dict[str, Any]:
    return {
        "size": CANDIDATES,
        "sort": [{"@timestamp": "desc"}],
        "query": {
            "bool": {
                "filter": [
                    {"term": {"cluster.id": str(cluster_id)}},
                    {"terms": {"action": list(rule.actions)}},
                    {
                        "range": {
                            "@timestamp": {
                                "gte": window_start(change).isoformat(),
                                "lte": (change.ts + AFTER).isoformat(),
                            }
                        }
                    },
                ]
            }
        },
    }


async def correlate(
    sessionmaker: async_sessionmaker[AsyncSession],
    store: TelemetryStore,
    coverage: dict[int, datetime],
    *,
    covered_until_ms: int,
) -> int:
    """Give changes their actor once the audit log has been read past them. coverage: cluster id -> its
    oldest audit event read; a change that may have happened before that is left without an answer."""
    if not coverage:
        return 0
    now = datetime.now(UTC)
    until = datetime.fromtimestamp(covered_until_ms / 1000, UTC) - SETTLED
    earliest = func.greatest(
        func.coalesce(ChangeEvent.since - AFTER, ChangeEvent.ts - LOOKBACK), ChangeEvent.ts - MAX_WINDOW
    )
    async with sessionmaker() as db:
        changes = list(
            await db.scalars(
                select(ChangeEvent)
                .where(
                    or_(
                        *(
                            (ChangeEvent.cluster_id == c) & (earliest >= start)
                            for c, start in coverage.items()
                        )
                    ),
                    ChangeEvent.actor.is_(None),
                    ChangeEvent.kind.in_(list(RULES)),
                    ChangeEvent.ts >= now - MAX_AGE,
                    ChangeEvent.ts <= until,
                )
                .order_by(ChangeEvent.id)
                .limit(BATCH)
            )
        )
        if not changes:
            return 0
        bodies = [_window_query(c.cluster_id, c, RULES[c.kind]) for c in changes]
        answers = await store.msearch("audit-events", bodies)
        found = 0
        for change, answer in zip(changes, answers, strict=True):
            if answer is None:
                continue  # that search failed: try again next time
            events = [hit["_source"] for hit in answer.get("hits", {}).get("hits", [])]
            actor = decide(change, RULES[change.kind], events)
            change.actor = {**actor, "checked_at": now.isoformat()}
            found += actor["status"] == "found"
        await db.commit()
    log.info("audit.correlated", changes=len(changes), found=found)
    return found
