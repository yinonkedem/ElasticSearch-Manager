"""Applies collected items to the database: one item at a time per cluster, one transaction each."""

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, Protocol

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from esm.collect.jobs import Item, JobContext
from esm.db.models import ChangeEvent, Cluster, ClusterState, EsFamily, EsIndex
from esm.es import api
from esm.es.client import ESError, ESUnavailable
from esm.i18n import T, t
from esm.ingest import cluster as cluster_items
from esm.ingest import indices, objects, usage
from esm.ingest.context import IngestContext

log = structlog.get_logger("esm.ingest")

Handler = Callable[[IngestContext, Item], Awaitable[None]]
HANDLERS: dict[str, Handler] = {
    "identity": cluster_items.apply_identity,
    "health": cluster_items.apply_health,
    "nodes": cluster_items.apply_nodes,
    "shards": cluster_items.apply_shards,
    "indices": indices.apply_indices,
    "metadata": indices.apply_metadata,
    "objects": objects.apply_objects,
    "usage": usage.apply_usage,
    "components": cluster_items.apply_components,
}
# Field usage is read from the newest indices of each family (they reflect today's searches).
USAGE_INDICES_PER_FAMILY = 3


class MetricsWriter(Protocol):
    async def write(self, documents: list[tuple[str, dict[str, Any]]]) -> None: ...


def last_success(run: dict[str, Any] | None) -> datetime | None:
    """When a job last ran without error, from its entry in cluster_state.jobs."""
    if not run:
        return None
    value = run.get("at") if run.get("ok") else run.get("last_ok_at")
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def describe_error(exc: BaseException) -> str:
    if isinstance(exc, ESError) and exc.status == 401:
        return t("Elasticsearch rejected the credentials (HTTP 401).")
    if isinstance(exc, TimeoutError):
        return t("The cluster did not answer in time.")
    return str(exc) or type(exc).__name__


class Ingestor:
    def __init__(
        self, sessionmaker: async_sessionmaker[AsyncSession], metrics: MetricsWriter | None = None
    ) -> None:
        self._sessionmaker = sessionmaker
        self._metrics = metrics
        self._locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def _state(self, db: AsyncSession, cluster_id: int) -> ClusterState:
        state = await db.get(ClusterState, cluster_id)
        if state is None:
            state = ClusterState(cluster_id=cluster_id, summary={}, baselines={}, jobs={})
            db.add(state)
        return state

    async def apply(self, cluster_id: int, item: Item) -> int:
        """Apply one item; returns the number of change events it produced."""
        handler = HANDLERS[item["type"]]
        async with self._locks[cluster_id]:
            async with self._sessionmaker() as db:
                cluster = await db.get(Cluster, cluster_id)
                if cluster is None:
                    return 0
                state = await self._state(db, cluster_id)
                ctx = IngestContext(db=db, cluster=cluster, state=state, now=datetime.now(UTC))
                ctx.since = last_success((state.jobs or {}).get(item.get("job") or ""))
                await handler(ctx, item)
                if item.get("job"):
                    state.jobs = {
                        **(state.jobs or {}),
                        item["job"]: {"at": ctx.now.isoformat(), "ok": True, "ms": item.get("duration_ms")},
                    }
                await db.commit()
                events, documents = ctx.events, ctx.telemetry
        if documents and self._metrics:
            await self._metrics.write(documents)
        return events

    async def apply_error(self, cluster_id: int, job: str, exc: BaseException) -> None:
        message = describe_error(exc)[:1000]
        if isinstance(exc, ESUnavailable) or (isinstance(exc, TimeoutError) and job == "health"):
            status = "unreachable"
        elif isinstance(exc, ESError) and exc.status == 401:
            status = "auth_failed"
        else:
            status = "error"
        async with self._locks[cluster_id]:
            async with self._sessionmaker() as db:
                cluster = await db.get(Cluster, cluster_id)
                if cluster is None:
                    return
                state = await self._state(db, cluster_id)
                now = datetime.now(UTC)
                if job in ("identity", "health") or status != "error":
                    if cluster.status == "ok" and (state.baselines or {}).get("health"):
                        db.add(
                            ChangeEvent(
                                ts=now,
                                cluster_id=cluster_id,
                                kind=f"cluster.{status}",
                                object_kind="cluster",
                                object_name=cluster.slug,
                                severity="critical",
                                summary=T(
                                    "{cluster} cannot be collected: {message}",
                                    cluster=cluster.name,
                                    message=message,
                                ).render("en"),
                                summary_msg=T(
                                    "{cluster} cannot be collected: {message}",
                                    cluster=cluster.name,
                                    message=message,
                                ).as_json(),
                            )
                        )
                    cluster.status = status
                    cluster.status_message = message
                previous = last_success((state.jobs or {}).get(job))
                state.jobs = {
                    **(state.jobs or {}),
                    job: {
                        "at": now.isoformat(),
                        "ok": False,
                        "error": message[:500],
                        "last_ok_at": previous.isoformat() if previous else None,
                    },
                }
                await db.commit()
        log.warning("collect.job_failed", cluster_id=cluster_id, job=job, error=message)

    async def job_context(self, cluster_id: int) -> JobContext:
        async with self._sessionmaker() as db:
            cluster = await db.get(Cluster, cluster_id)
            if cluster is None:
                return JobContext()
            visible = set(
                await db.scalars(
                    select(EsFamily.key).where(
                        EsFamily.cluster_id == cluster_id,
                        EsFamily.hidden.is_(False),
                        EsFamily.deleted_at.is_(None),
                    )
                )
            )
            rows = await db.execute(
                select(
                    EsIndex.uuid,
                    EsIndex.name,
                    EsIndex.mapping_version,
                    EsIndex.settings_version,
                    EsIndex.aliases_version,
                    EsIndex.status,
                    EsIndex.has_nested,
                    EsIndex.family_key,
                    EsIndex.created_at_es,
                ).where(EsIndex.cluster_id == cluster_id, EsIndex.deleted_at.is_(None))
            )
            known: dict[str, tuple[int | None, int | None, int | None, str | None]] = {}
            nested: list[str] = []
            by_family: dict[str, list[tuple[float, str]]] = {}
            for uuid, name, mapping_v, settings_v, aliases_v, status, has_nested, family, created in rows:
                known[uuid] = (mapping_v, settings_v, aliases_v, status)
                if has_nested:
                    nested.append(name)
                if family in visible and status == "open":
                    by_family.setdefault(family, []).append((created.timestamp() if created else 0.0, name))
            newest = [
                name
                for members in by_family.values()
                for _, name in sorted(members, reverse=True)[:USAGE_INDICES_PER_FAMILY]
            ]
            return JobContext(
                gates=api.Gates(api.parse_version(cluster.version or "")),
                capabilities=cluster.capabilities or {},
                known_versions=known,
                nested_indices=nested,
                usage_indices=newest,
                health_status=cluster.health,
                reachable=cluster.status not in ("unreachable", "auth_failed"),
            )
