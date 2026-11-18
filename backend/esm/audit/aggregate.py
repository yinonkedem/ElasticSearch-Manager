"""Turns audit events into what ES Manager keeps: per-minute counts and the events worth keeping one by one.

One request to Elasticsearch writes several audit events (a bulk: the request, one per shard, one per
document). Events with the same request id are merged first, so counts are requests, not events.

- Counts ("activity"): requests per minute, cluster, principal (user or API key), category, action,
  target (index pattern) and outcome. Reads and writes are only counted.
- Kept one by one ("events"): security changes, admin actions (create, delete, mapping, settings,
  templates, policies...), refused requests, failed sign-ins and run-as. Without request bodies.
"""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from esm.audit import events as ev
from esm.audit.describe import change_parts, describe

# Admin actions that change nothing structural and can run very often: counted, not kept one by one.
ROUTINE_ADMIN = frozenset(
    {
        "indices:admin/refresh",
        "indices:admin/flush",
        "indices:admin/synced_flush",
        "indices:admin/cache/clear",
        "indices:admin/seq_no/global_checkpoint_sync",
        "indices:admin/seq_no/retention_lease_sync",
    }
)
# Repeats of one refused or failed request (an app retrying) kept per window; all of them are counted.
MAX_REPEATS = 20
RUN_AS = ("run_as_granted", "run_as_denied")
MAX_CHANGE_BYTES = 4000


@dataclass(frozen=True, slots=True)
class Target:
    family: str | None  # the index pattern (family key) the name belongs to, when known
    name: str  # what the request named: an index, alias, data stream or wildcard


# (cluster id, names in a request) -> where they belong
Resolve = Callable[[int, tuple[str, ...]], list[Target]]


def no_resolve(_cluster_id: int, names: tuple[str, ...]) -> list[Target]:
    return [Target(None, name) for name in names]


@dataclass(slots=True)
class Request:
    cluster_id: int
    events: list[ev.AuditEvent] = field(default_factory=list)

    @property
    def main(self) -> ev.AuditEvent:
        """The event a request is counted as: the client's own action (a bulk, a search), not a shard
        sub-request, nor an index the bulk created on its way."""
        transport = [e for e in self.events if e.layer == "transport" and e.action]
        top = [e for e in transport if not ev.is_sub_request(e)]
        data = [e for e in top if (e.action or "").startswith("indices:data/")]
        others = [e for e in self.events if e.layer != ev.SECURITY_CHANGE]
        return (data or top or transport or others or self.events)[0]

    @property
    def change_event(self) -> ev.AuditEvent | None:
        return next((e for e in self.events if e.layer == ev.SECURITY_CHANGE), None)

    @property
    def principal(self) -> ev.Principal | None:
        for event in self.events:
            if event.layer != ev.SECURITY_CHANGE and (found := ev.principal(event)):
                return found
        return None

    @property
    def outcome(self) -> str:
        outcomes = {e.outcome for e in self.events}
        return ev.FAILED if ev.FAILED in outcomes else ev.DENIED if ev.DENIED in outcomes else ev.SUCCESS

    @property
    def category(self) -> str:
        if self.change_event:
            return ev.SECURITY
        main = self.main
        return ev.category(ev.normalize_action(main.action), main.event_action, main.layer)

    @property
    def names(self) -> tuple[str, ...]:
        seen: dict[str, None] = {}
        for event in self.events:
            for name in event.indices:
                seen.setdefault(name, None)
        return tuple(seen)

    @property
    def denied_names(self) -> set[str]:
        return {name for e in self.events if e.outcome == ev.DENIED for name in e.indices}

    @property
    def roles(self) -> tuple[str, ...]:
        return next((e.roles for e in self.events if e.roles), ())

    def first(self, attribute: str) -> Any:
        return next((v for e in self.events if (v := getattr(e, attribute))), None)

    def kept(self) -> list[tuple[str, ev.AuditEvent]]:
        """What is kept one by one, each with the event that stands for it: a security change, run-as, a
        refusal, a failed sign-in, or every admin action (a bulk may create an index on its way)."""
        change = self.change_event
        if change or (self.category == ev.SECURITY and self.outcome == ev.SUCCESS):
            return [("security", change or self.main)]
        if run_as := next((e for e in self.events if e.event_action in RUN_AS), None):
            return [("run_as", run_as)]
        for outcome in (ev.FAILED, ev.DENIED):
            if refused := next((e for e in self.events if e.outcome == outcome), None):
                return [(outcome, refused)]
        admin: dict[tuple[str, tuple[str, ...]], ev.AuditEvent] = {}
        for event in self.events:
            if event.layer != "transport" or not event.action or ev.is_sub_request(event):
                continue
            action = ev.normalize_action(event.action) or ""
            if ev.category(action, event.event_action, event.layer) != ev.ADMIN or action in ROUTINE_ADMIN:
                continue
            if event.automatic and action == "indices:admin/rollover":
                continue  # lifecycle checks ask for a rollover every few minutes: only real ones are kept
            admin.setdefault((action, event.indices), event)
        return [("admin", event) for event in admin.values()]


@dataclass(slots=True)
class Seen:
    """One principal in one cluster during a window."""

    principal: ev.Principal
    roles: tuple[str, ...] = ()
    first: datetime | None = None
    last: datetime | None = None
    last_ip: str | None = None
    requests: int = 0
    denied: int = 0
    failed: int = 0
    last_denied: datetime | None = None
    last_failed: datetime | None = None


@dataclass
class Digest:
    activity: list[dict[str, Any]]
    events: list[dict[str, Any]]
    principals: dict[tuple[int, str], Seen]
    stats: Counter[str]


def _minute(ts: datetime) -> datetime:
    return ts.replace(second=0, microsecond=0)


def _change_summary(change: dict[str, Any]) -> dict[str, Any]:
    op, kind, name = change_parts(change)
    details = change
    if len(repr(details)) > MAX_CHANGE_BYTES:
        details = {"truncated": True}
    return {"op": op, "object": kind, "name": name, "details": details}


class Digester:
    """Collects one window of events; `finish` returns what to store. A request's events come in any order."""

    def __init__(
        self, resolve: Resolve = no_resolve, *, own_principals: frozenset[str] = frozenset()
    ) -> None:
        self._resolve = resolve
        self._own = own_principals  # ES Manager's own accounts: their routine work is left out
        self._requests: dict[tuple[int, str], Request] = {}
        self._loose = 0
        self.stats: Counter[str] = Counter()

    def add(self, cluster_id: int, event: ev.AuditEvent) -> None:
        self.stats["events"] += 1
        if event.event_action in ("connection_granted", "realm_authentication_failed"):
            # Connections; and each realm's try, already summed up by authentication_failed.
            self.stats["ignored"] += 1
            return
        if event.request_id:
            key = (cluster_id, event.request_id)
        else:
            self._loose += 1
            key = (cluster_id, f"-{self._loose}")
        request = self._requests.get(key)
        if request is None:
            request = self._requests[key] = Request(cluster_id)
        request.events.append(event)

    def finish(self) -> Digest:
        counts: Counter[tuple[Any, ...]] = Counter()
        kept: list[dict[str, Any]] = []
        repeats: Counter[tuple[Any, ...]] = Counter()
        principals: dict[tuple[int, str], Seen] = {}
        for request in self._requests.values():
            main = request.main
            if all(e.layer == "rest" and e.event_action == "authentication_success" for e in request.events):
                self.stats["ignored"] += 1  # the transport event of the same request is counted instead
                continue
            principal = request.principal or ev.UNKNOWN
            outcome, category = request.outcome, request.category
            keep = request.kept()
            if principal.key in self._own and outcome == ev.SUCCESS and not keep:
                self.stats["own"] += 1
                continue
            ts = min(e.ts for e in request.events)
            action = ev.normalize_action(main.action) or main.event_action
            targets = self._resolve(request.cluster_id, request.names) if request.names else []
            denied = request.denied_names
            ip = request.first("origin_ip")
            for target in targets or [Target(None, "")]:
                target_outcome = ev.DENIED if target.name in denied else outcome
                counts[
                    (
                        request.cluster_id,
                        _minute(ts),
                        principal,
                        category,
                        action,
                        target.family,
                        target.name if target.family is None else "",
                        target_outcome,
                        ip,
                        main.origin_type,
                    )
                ] += 1
            self._see(principals, request, principal, ts, ip, outcome)
            for kind, event in keep:
                group = (request.cluster_id, principal.key, kind, event.action, outcome)
                repeats[group] += 1
                if kind in (ev.DENIED, ev.FAILED) and repeats[group] > MAX_REPEATS:
                    self.stats["repeats_not_kept"] += 1
                    continue
                kept.append(self._event(request, principal, kind, event, ip))
        self.stats["requests"] = len(self._requests)
        activity = [
            {
                "cluster_id": cluster_id,
                "@timestamp": minute,
                "principal": {
                    "key": principal.key,
                    "type": principal.type,
                    "name": principal.name,
                    "realm": principal.realm,
                    "owner": principal.owner,
                },
                "category": category,
                "action": action,
                "target": {"family": family, "name": name or None},
                "outcome": outcome,
                "origin": {"ip": ip, "type": origin_type},
                "requests": count,
            }
            for (
                cluster_id,
                minute,
                principal,
                category,
                action,
                family,
                name,
                outcome,
                ip,
                origin_type,
            ), count in (counts.items())
        ]
        return Digest(activity=activity, events=kept, principals=principals, stats=self.stats)

    @staticmethod
    def _see(
        principals: dict[tuple[int, str], Seen],
        request: Request,
        principal: ev.Principal,
        ts: datetime,
        ip: str | None,
        outcome: str,
    ) -> None:
        seen = principals.get((request.cluster_id, principal.key))
        if seen is None:
            seen = principals[(request.cluster_id, principal.key)] = Seen(principal)
        if principal.realm and not seen.principal.realm:
            seen.principal = principal
        seen.roles = request.roles or seen.roles
        seen.first = min(seen.first or ts, ts)
        if seen.last is None or ts >= seen.last:
            seen.last, seen.last_ip = ts, ip or seen.last_ip
        seen.requests += 1
        if outcome == ev.DENIED:
            seen.denied += 1
            seen.last_denied = max(seen.last_denied or ts, ts)
        elif outcome == ev.FAILED:
            seen.failed += 1
            seen.last_failed = max(seen.last_failed or ts, ts)

    def _event(
        self, request: Request, principal: ev.Principal, kind: str, event: ev.AuditEvent, ip: str | None
    ) -> dict[str, Any]:
        """One kept event. A security change is stored under its own event (its author's event may come
        later, or never); the transport event of the same request says which action it was."""
        change = event.change if event.layer == ev.SECURITY_CHANGE else {}
        acting = request.main if change else event
        action = ev.normalize_action(acting.action) or event.event_action
        names = list(event.indices if kind in ("admin", ev.DENIED) else request.names)
        targets = self._resolve(request.cluster_id, tuple(names)) if names else []
        url_path = request.first("url_path")
        run_by = request.first("run_by")
        return {
            "id": event.doc_id,
            "cluster_id": request.cluster_id,
            "@timestamp": event.ts if kind == "admin" else min(e.ts for e in request.events),
            "kind": kind,
            "outcome": request.outcome if kind != "admin" else ev.SUCCESS,
            "category": request.category if kind != "admin" else ev.ADMIN,
            "event_action": event.event_action,
            "layer": acting.layer,
            "action": action,
            "request": {"id": event.request_id, "name": acting.request_name},
            "principal": {
                "key": principal.key,
                "type": principal.type,
                "name": principal.name,
                "realm": principal.realm,
                "owner": principal.owner,
                "roles": list(request.roles),
            },
            "run_by": run_by,
            "origin": {"type": acting.origin_type, "ip": ip},
            "indices": names,
            "target": {"family": sorted({t.family for t in targets if t.family})},
            "url": {"path": url_path},
            "http": {"method": request.first("method")},
            "change": _change_summary(change) if change else None,
            "automatic": acting.automatic,
            "opaque_id": request.first("opaque_id"),
            "trace_id": request.first("trace_id"),
            "summary": describe(
                actor=principal.name,
                kind=kind,
                action=action,
                event_action=event.event_action,
                targets=names,
                change=change,
                url_path=url_path,
                origin_ip=ip,
                automatic=acting.automatic,
                run_by=run_by,
            ),
            "source": {"doc": event.doc_id},
        }
