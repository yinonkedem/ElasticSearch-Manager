"""Reads each audit data stream window by window, and stores what it means in the telemetry store.

A window is [cursor, upper) of the stream's tail field: the time each document reached the stream
(event.ingested, or @timestamp for raw lines, which Filebeat stamps as it reads them). Windows follow each
other without overlap, and a window stays a minute behind now so documents still being written land in
the next one. Before a window is read its end is saved: after a failure the very same window is read again,
and the documents it writes get the same ids, so nothing is counted twice.
"""

import asyncio
import base64
import fnmatch
import hashlib
import time
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import case, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from esm.audit import events as ev
from esm.audit.aggregate import Digest, Digester, Seen, Target
from esm.audit.correlate import correlate
from esm.clusters import cluster_connection, secret_box
from esm.config import Settings
from esm.crypto import SecretBox
from esm.db.models import AuditPrincipal, AuditSource, Cluster, EsIndex
from esm.es.client import ESClient, ESError
from esm.i18n import t
from esm.telemetry.config import SETTING as TELEMETRY_SETTING
from esm.telemetry.config import load_setting, store_config
from esm.telemetry.store import TelemetryStore

log = structlog.get_logger("esm.audit")

DEFAULT_PATTERN = "logs-elasticsearch.audit-*"
SETTLE_MS = 60_000  # documents younger than this may still be in flight: read them next time
MAX_WINDOW_MS = 3_600_000
MIN_WINDOW_MS = 60_000
MAX_EVENTS = 50_000  # per window: a busy stream gets smaller windows
PAGE = 2_000
RUN_SECONDS = 50  # per source and run, so one busy stream does not hold up the others
# Names a deleted index still resolves to its index pattern for this long (deletes, late events).
DELETED_NAMES_DAYS = 30
AUTHOR_LOOKUP_MS = 600_000
WIDE_PATTERN_FAMILIES = 3  # a wildcard matching more index patterns than this stays a wildcard


@dataclass(frozen=True)
class ClusterRef:
    id: int
    slug: str
    env: str


def tail_field(profile: str) -> str:
    return ev.TAIL_FIELD.get(profile, "@timestamp")


def _fields(profile: str) -> dict[str, str]:
    a = "elasticsearch.audit." if profile == ev.ECS else ""
    return {
        "event_action": "event.action",
        "action": f"{a}action",
        "request_name": f"{a}request.name",
        "origin_type": f"{a}origin.type",
        "request_id": f"{a}request.id",
    }


def noise_filter(profile: str) -> dict[str, Any]:
    """Granted events that only repeat part of a bigger request, left out by Elasticsearch already:
    shard and node sub-requests (except bulk[s], which names the indices a bulk wrote to), each document
    of a bulk, and work a node does on its own (except admin actions, e.g. lifecycle deleting an index)."""
    f = _fields(profile)
    action = f["action"]
    admin = [{"prefix": {action: "indices:admin/"}}, {"prefix": {action: "cluster:admin/"}}]
    return {
        "bool": {
            "filter": [
                {"term": {f["event_action"]: "access_granted"}},
                {
                    "bool": {
                        "should": [
                            {
                                "bool": {
                                    "filter": [{"wildcard": {action: "*]"}}],
                                    "must_not": [{"term": {action: "indices:data/write/bulk[s]"}}],
                                }
                            },
                            {"term": {f["request_name"]: "BulkItemRequest"}},
                            {
                                "bool": {
                                    "filter": [{"term": {f["origin_type"]: "local_node"}}],
                                    "must_not": admin,
                                }
                            },
                            {
                                "bool": {
                                    "filter": [
                                        {"term": {f["origin_type"]: "local_node"}},
                                        {"term": {action: "indices:admin/rollover"}},
                                    ]
                                }
                            },
                        ],
                        "minimum_should_match": 1,
                    }
                },
            ]
        }
    }


def window_query(profile: str, lower: int, upper: int) -> dict[str, Any]:
    field = tail_field(profile)
    return {
        "bool": {
            "filter": [{"range": {field: {"gte": lower, "lt": upper, "format": "epoch_millis"}}}],
            "must_not": [noise_filter(profile)],
        }
    }


SOURCE_EXCLUDES = ["agent", "ecs", "input", "log", "host", "fileset", "service", "related", "data_stream"]


async def read_window(
    es: ESClient, pattern: str, profile: str, lower: int, upper: int
) -> Iterable[tuple[dict[str, Any], ev.AuditEvent | None]]:
    """Every document of the window, oldest first, read from one point in time."""
    pit = (await es.post(f"/{pattern}/_pit", keep_alive="2m"))["id"]
    results: list[tuple[dict[str, Any], ev.AuditEvent | None]] = []
    try:
        after: list[Any] | None = None
        while True:
            body: dict[str, Any] = {
                "size": PAGE,
                "query": window_query(profile, lower, upper),
                "sort": [{tail_field(profile): "asc"}, {"_shard_doc": "asc"}],
                "pit": {"id": pit, "keep_alive": "2m"},
                "_source": {"excludes": SOURCE_EXCLUDES},
                "track_total_hits": False,
            }
            if after:
                body["search_after"] = after
            page = await es.post("/_search", body)
            pit = page.get("pit_id", pit)
            hits = page.get("hits", {}).get("hits", [])
            for hit in hits:
                results.append((hit, ev.parse(hit, profile)))
            if len(hits) < PAGE:
                return results
            after = hits[-1]["sort"]
    finally:
        try:
            await es.request("DELETE", "/_pit", json={"id": pit})
        except Exception as exc:  # it expires on its own
            log.debug("audit.pit_close_failed", error=str(exc))


class Resolver:
    """Index, alias and data stream names -> the index pattern (family) they belong to, per cluster."""

    def __init__(self, names: dict[int, dict[str, str | None]]) -> None:
        self._names = names
        self._cache: dict[tuple[int, str], list[Target]] = {}

    @classmethod
    async def load(cls, db: AsyncSession, cluster_ids: Iterable[int]) -> "Resolver":
        since = datetime.now(UTC) - timedelta(days=DELETED_NAMES_DAYS)
        rows = await db.execute(
            select(
                EsIndex.cluster_id, EsIndex.name, EsIndex.family_key, EsIndex.data_stream, EsIndex.aliases
            ).where(
                EsIndex.cluster_id.in_(list(cluster_ids)),
                or_(EsIndex.deleted_at.is_(None), EsIndex.deleted_at > since),
            )
        )
        names: dict[int, dict[str, str | None]] = {}
        for cluster_id, name, family, data_stream, aliases in rows:
            known = names.setdefault(cluster_id, {})
            for value in (name, data_stream, *(a.get("alias") for a in aliases or [])):
                if not value:
                    continue
                # A name shared by several patterns (an alias over two of them) belongs to none.
                known[value] = family if known.get(value, family) == family else None
        return cls(names)

    def __call__(self, cluster_id: int, names: tuple[str, ...]) -> list[Target]:
        targets: dict[Target, None] = {}
        for name in names:
            if name.startswith("-"):
                continue  # an exclusion inside a wildcard expression
            for target in self._one(cluster_id, name):
                targets.setdefault(target, None)
        return list(targets)

    def _one(self, cluster_id: int, name: str) -> list[Target]:
        cached = self._cache.get((cluster_id, name))
        if cached is not None:
            return cached
        known = self._names.get(cluster_id, {})
        if name in known:
            result = [Target(known[name], name)]
        elif "*" in name and ":" not in name:
            families = {f for n, f in known.items() if f and fnmatch.fnmatchcase(n, name)}
            if 0 < len(families) <= WIDE_PATTERN_FAMILIES:
                result = [Target(f, name) for f in sorted(families)]
            else:
                result = [Target(None, name)]
        else:
            result = [Target(None, name)]
        self._cache[(cluster_id, name)] = result
        return result


def own_principals(
    clusters: Iterable[Cluster], telemetry: dict[str, Any] | None, box: SecretBox
) -> frozenset[str]:
    """ES Manager's own accounts: collection users and keys, and the telemetry writer."""
    secrets = [c.credentials_enc for c in clusters if c.credentials_enc]
    if telemetry and telemetry.get("credentials_enc"):
        secrets.append(telemetry["credentials_enc"])
    keys: set[str] = set()
    for secret in secrets:
        try:
            creds = box.decrypt(secret)
        except Exception:  # noqa: S112 - unreadable with this master key: it is simply not known
            continue
        if creds.get("username"):
            keys.add(f"user:{creds['username']}")
        if creds.get("api_key"):
            try:
                key_id = base64.b64decode(creds["api_key"]).decode().split(":", 1)[0]
            except ValueError:
                continue
            keys.add(f"apikey:{key_id}")
    return frozenset(keys)


def _id(*parts: Any) -> str:
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode()).hexdigest()[:40]


def documents(
    digest: Digest, clusters: dict[int, ClusterRef], window: str
) -> tuple[list[tuple[str, dict[str, Any]]], list[tuple[str, dict[str, Any]]]]:
    """Digest -> (activity, events) documents with ids that are the same each time a window is read."""

    def where(cluster_id: int) -> dict[str, Any]:
        ref = clusters[cluster_id]
        return {"cluster": {"id": str(ref.id), "slug": ref.slug}, "env": ref.env}

    activity = []
    for row in digest.activity:
        doc = {**{k: v for k, v in row.items() if k != "cluster_id"}, **where(row["cluster_id"])}
        doc["@timestamp"] = row["@timestamp"].isoformat()
        key = (
            row["cluster_id"],
            doc["@timestamp"],
            row["principal"]["key"],
            row["category"],
            row["action"],
            row["target"]["family"],
            row["target"]["name"],
            row["outcome"],
            row["origin"]["ip"],
            row["origin"]["type"],
        )
        activity.append((_id(window, *key), doc))
    kept = []
    for row in digest.events:
        doc = {**{k: v for k, v in row.items() if k not in ("cluster_id", "id")}, **where(row["cluster_id"])}
        doc["@timestamp"] = row["@timestamp"].isoformat()
        kept.append((_id(row["id"]), doc))
    return activity, kept


async def save_principals(db: AsyncSession, seen: dict[tuple[int, str], Seen]) -> None:
    if not seen:
        return
    table = AuditPrincipal.__table__
    rows = [
        {
            "cluster_id": cluster_id,
            "key": key,
            "type": s.principal.type,
            "name": s.principal.name[:300],
            "realm": s.principal.realm,
            "owner": s.principal.owner,
            "roles": list(s.roles),
            "first_seen_at": s.first,
            "last_seen_at": s.last,
            "last_ip": s.last_ip,
            "last_denied_at": s.last_denied,
            "last_failed_at": s.last_failed,
        }
        for (cluster_id, key), s in seen.items()
    ]
    statement = insert(AuditPrincipal).values(rows)
    new, old = statement.excluded, table.c
    newer = new.last_seen_at >= old.last_seen_at
    await db.execute(
        statement.on_conflict_do_update(
            index_elements=["cluster_id", "key"],
            set_={
                "type": new.type,
                "name": new.name,
                "realm": func.coalesce(new.realm, old.realm),
                "owner": func.coalesce(new.owner, old.owner),
                "roles": case((newer & (func.cardinality(new.roles) > 0), new.roles), else_=old.roles),
                "first_seen_at": func.least(old.first_seen_at, new.first_seen_at),
                "last_seen_at": func.greatest(old.last_seen_at, new.last_seen_at),
                "last_ip": case((newer, func.coalesce(new.last_ip, old.last_ip)), else_=old.last_ip),
                "last_denied_at": func.greatest(old.last_denied_at, new.last_denied_at),
                "last_failed_at": func.greatest(old.last_failed_at, new.last_failed_at),
            },
        )
    )


async def find_authors(es: ESClient, pattern: str, profile: str, kept: list[dict[str, Any]]) -> int:
    """Security changes whose author's event was not in the window: look up the other events of the same
    request (they name the user or API key that made the change)."""
    missing = {
        doc["request"]["id"]: doc
        for doc in kept
        if doc["principal"]["key"] == "unknown" and (doc.get("request") or {}).get("id")
    }
    if not missing:
        return 0
    times = [doc["@timestamp"] for doc in missing.values()]
    lower = int(min(times).timestamp() * 1000) - AUTHOR_LOOKUP_MS
    upper = int(max(times).timestamp() * 1000) + AUTHOR_LOOKUP_MS
    time_field = "@timestamp"
    body = {
        "size": 500,
        "query": {
            "bool": {
                "filter": [
                    {"terms": {_fields(profile)["request_id"]: sorted(missing)[:500]}},
                    {"range": {time_field: {"gte": lower, "lte": upper, "format": "epoch_millis"}}},
                ]
            }
        },
        "_source": {"excludes": SOURCE_EXCLUDES},
    }
    found = 0
    for hit in (await es.post(f"/{pattern}/_search", body)).get("hits", {}).get("hits", []):
        event = ev.parse(hit, profile)
        if not event or event.layer == ev.SECURITY_CHANGE or not event.request_id:
            continue
        doc = missing.get(event.request_id)
        author = ev.principal(event)
        if doc is None or author is None or doc["principal"]["key"] != "unknown":
            continue
        doc["principal"] = {
            "key": author.key,
            "type": author.type,
            "name": author.name,
            "realm": author.realm,
            "owner": author.owner,
            "roles": list(event.roles),
        }
        doc["origin"] = {"type": event.origin_type, "ip": event.origin_ip}
        doc["summary"] = author.name + doc["summary"].removeprefix("someone")
        found += 1
    return found


def seen_clusters(known: dict[str, Any], window: dict[str, datetime], now: str) -> dict[str, Any]:
    """cluster id -> {"from": its oldest audit event read, "seen_at": when its events were last read}."""
    clusters = dict(known)
    for cid, oldest in window.items():
        entry = clusters.get(cid)
        known_from = entry.get("from") if isinstance(entry, dict) else None
        start = datetime.fromisoformat(known_from) if known_from else oldest
        clusters[cid] = {"from": min(start, oldest).isoformat(), "seen_at": now}
    return clusters


def audit_coverage(source: AuditSource) -> dict[int, datetime]:
    """cluster id -> the oldest audit event read for it: changes before that cannot be matched."""
    coverage = {}
    for cid, entry in ((source.stats or {}).get("clusters") or {}).items():
        if isinstance(entry, dict) and entry.get("from"):
            coverage[int(cid)] = datetime.fromisoformat(entry["from"])
    return coverage


class Clusters:
    """Finds the registered cluster an event belongs to: by uuid, else by name, else (when the event names
    no cluster at all) the cluster that holds the stream."""

    def __init__(self, clusters: list[Cluster], host: Cluster) -> None:
        self._by_uuid = {c.cluster_uuid: c for c in clusters if c.cluster_uuid}
        self._by_name = {c.es_cluster_name: c for c in clusters if c.es_cluster_name}
        self._host = host
        self.refs = {c.id: ClusterRef(c.id, c.slug, c.environment.slug) for c in clusters}

    def of(self, event: ev.AuditEvent) -> Cluster | None:
        if event.cluster_uuid:
            return self._by_uuid.get(event.cluster_uuid)
        if event.cluster_name:
            return self._by_name.get(event.cluster_name)
        return self._host


async def newest_document(es: ESClient, pattern: str) -> dict[str, Any] | None:
    found = await es.post(
        f"/{pattern}/_search",
        {"size": 1, "sort": [{"@timestamp": "desc"}], "_source": {"excludes": SOURCE_EXCLUDES}},
        ignore_unavailable=True,
    )
    hits: list[dict[str, Any]] = found.get("hits", {}).get("hits", [])
    return hits[0] if hits else None


async def detect_profile(es: ESClient, pattern: str) -> str | None:
    """The shape of the newest document in the stream; None while it is empty."""
    newest = await newest_document(es, pattern)
    return ev.detect(ev.flatten(newest.get("_source") or {})) if newest else None


class AuditReader:
    """Reads every enabled audit source: by the worker once a minute (automatic collection), or when someone
    presses the audit scan of a cluster (on demand)."""

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings) -> None:
        self._sessionmaker = sessionmaker
        self._settings = settings
        self._bootstrapped: set[str] = set()

    async def run(self, cluster_id: int | None = None) -> dict[int, dict[str, Any]]:
        """Read every enabled source, or (the audit scan) those stored on one cluster."""
        query = select(AuditSource).where(AuditSource.enabled.is_(True))
        if cluster_id is not None:
            query = query.where(AuditSource.cluster_id == cluster_id)
        async with self._sessionmaker() as db:
            sources = list(await db.scalars(query))
            telemetry = await load_setting(db, TELEMETRY_SETTING)
        if not sources:
            return {}
        box = secret_box(self._settings)
        config = store_config(telemetry, box) if telemetry else None
        if config is None:
            await self._status_all(
                sources, "error", t("Set up the telemetry store first (Admin → Telemetry).")
            )
            return {}
        store = TelemetryStore(config, ca_bundle=self._settings.ca_bundle)
        results: dict[int, dict[str, Any]] = {}
        try:
            fingerprint = f"{config.conn.hosts}:{config.prefix}"
            if fingerprint not in self._bootstrapped:
                await store.bootstrap_audit()
                self._bootstrapped.add(fingerprint)
            for source in sources:
                try:
                    results[source.id] = await self._run_source(source.id, store, box, telemetry)
                except Exception as exc:
                    log.warning("audit.source_failed", source=source.id, error=str(exc))
                    await self._status(source.id, "error", str(exc)[:1000])
                    results[source.id] = {"ok": False, "error": str(exc)}
        except (ESError, OSError) as exc:
            await self._status_all(
                sources, "error", t("The telemetry store is not available: {error}", error=str(exc))[:1000]
            )
        finally:
            await store.aclose()
        return results

    async def _status(self, source_id: int, status: str, message: str | None) -> None:
        async with self._sessionmaker() as db:
            source = await db.get(AuditSource, source_id)
            if source:
                source.status, source.status_message = status, message
                source.last_run_at = datetime.now(UTC)
                await db.commit()

    async def _status_all(self, sources: list[AuditSource], status: str, message: str) -> None:
        for source in sources:
            await self._status(source.id, status, message)

    async def _run_source(
        self, source_id: int, store: TelemetryStore, box: SecretBox, telemetry: dict[str, Any] | None
    ) -> dict[str, Any]:
        async with self._sessionmaker() as db:
            source = await db.get(AuditSource, source_id)
            host = await db.get(Cluster, source.cluster_id) if source else None
            if source is None or host is None:
                return {"ok": False}
            all_clusters = list(await db.scalars(select(Cluster)))
            conn = cluster_connection(host, box)
        clusters = Clusters(all_clusters, host)
        own = own_principals(all_clusters, telemetry, box)
        started = time.monotonic()
        windows = 0
        caught_up = False
        async with ESClient(conn, ca_bundle=self._settings.ca_bundle) as es:
            profile = await self._profile(source_id, es)
            while time.monotonic() - started < RUN_SECONDS:
                if await self._window(source_id, es, store, profile, clusters, own) is None:
                    caught_up = True
                    break
                windows += 1
        async with self._sessionmaker() as db:
            source = await db.get(AuditSource, source_id)
            assert source is not None
            source.status = "ok" if caught_up else "catching_up"
            source.status_message = None
            source.last_run_at = datetime.now(UTC)
            await db.commit()
            coverage = audit_coverage(source)
            cursor = source.cursor_ms
        linked = await correlate(self._sessionmaker, store, coverage, covered_until_ms=cursor)
        return {"ok": True, "windows": windows, "caught_up": caught_up, "correlated": linked}

    async def _profile(self, source_id: int, es: ESClient) -> str:
        """The configured shape, or the one the newest document has (remembered once found)."""
        async with self._sessionmaker() as db:
            source = await db.get(AuditSource, source_id)
            assert source is not None
            if source.profile in ev.PROFILES:
                return source.profile
            if source.detected_profile:
                return source.detected_profile
            pattern = source.pattern
        profile = await detect_profile(es, pattern)
        if profile is None:
            return ev.RAW  # nothing to read yet: decided again once documents arrive
        async with self._sessionmaker() as db:
            source = await db.get(AuditSource, source_id)
            assert source is not None
            source.detected_profile = profile
            await db.commit()
        return profile

    async def _window(
        self,
        source_id: int,
        es: ESClient,
        store: TelemetryStore,
        profile: str,
        clusters: "Clusters",
        own: frozenset[str],
    ) -> int | None:
        """Read one window; returns its end, or None when there is nothing left to read yet."""
        async with self._sessionmaker() as db:
            source = await db.get(AuditSource, source_id)
            assert source is not None
            lower, upper = source.cursor_ms, source.pending_upper_ms
            pattern = source.pattern
        if upper is None:
            ready = int(time.time() * 1000) - SETTLE_MS
            upper = min(ready, lower + MAX_WINDOW_MS)
            if upper - lower < MIN_WINDOW_MS:
                return None
            count = await self._count(es, pattern, profile, lower, upper)
            while count > MAX_EVENTS and upper - lower > MIN_WINDOW_MS:
                upper = lower + max((upper - lower) // 2, MIN_WINDOW_MS)
                count = await self._count(es, pattern, profile, lower, upper)
            async with self._sessionmaker() as db:
                source = await db.get(AuditSource, source_id)
                assert source is not None
                source.pending_upper_ms = upper
                await db.commit()

        async with self._sessionmaker() as db:
            resolver = await Resolver.load(db, clusters.refs)
        digester = Digester(resolver, own_principals=own)
        seen: dict[str, datetime] = {}  # cluster id -> its oldest event in this window
        unknown: Counter[str] = Counter()
        unreadable = 0
        newest: datetime | None = None
        for _hit, event in await read_window(es, pattern, profile, lower, upper):
            if event is None:
                unreadable += 1
                continue
            cluster = clusters.of(event)
            if cluster is None:
                unknown[event.cluster_uuid or event.cluster_name or "?"] += 1
                continue
            seen[str(cluster.id)] = min(seen.get(str(cluster.id), event.ts), event.ts)
            newest = max(newest or event.ts, event.ts)
            digester.add(cluster.id, event)
        digest = digester.finish()
        found = await find_authors(es, pattern, profile, digest.events)
        activity, kept = documents(digest, clusters.refs, f"{source_id}:{lower}:{upper}")
        if activity:
            await store.write_with_ids("audit-activity", activity)
        if kept:
            # Changes are matched against these right after the window: they must be searchable by then.
            await store.write_with_ids("audit-events", kept, visible=True)

        now = datetime.now(UTC).isoformat()
        async with self._sessionmaker() as db:
            await save_principals(db, digest.principals)
            source = await db.get(AuditSource, source_id)
            assert source is not None
            source.cursor_ms, source.pending_upper_ms = upper, None
            if newest and (source.last_event_at is None or newest > source.last_event_at):
                source.last_event_at = newest
            stats = source.stats or {}
            source.stats = {
                "window": {"from": lower, "to": upper},
                "events": digest.stats["events"],
                "requests": digest.stats["requests"],
                "kept": len(kept),
                "counts": len(activity),
                "own": digest.stats["own"],
                "unreadable": unreadable,
                "authors_found": found,
                "lag_seconds": round(time.time() - upper / 1000),
                # Registered clusters whose events this stream holds: cluster id -> when last seen.
                "clusters": seen_clusters(stats.get("clusters") or {}, seen, now),
                # Events of clusters this portal does not know (another environment's?): uuid -> count.
                "unknown_clusters": dict(Counter(stats.get("unknown_clusters", {})) + unknown),
            }
            await db.commit()
        return upper

    @staticmethod
    async def _count(es: ESClient, pattern: str, profile: str, lower: int, upper: int) -> int:
        data = await es.post(f"/{pattern}/_count", {"query": window_query(profile, lower, upper)})
        return int(data.get("count", 0))


async def run_forever(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, stop: asyncio.Event, interval: float
) -> None:
    reader = AuditReader(sessionmaker, settings)
    while not stop.is_set():
        try:
            await reader.run()
        except Exception:
            log.exception("audit.run_failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except TimeoutError:
            pass
