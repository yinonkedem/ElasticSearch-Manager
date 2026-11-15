"""Runs collection jobs for every enabled cluster assigned to the central collector."""

import asyncio
import hashlib
import random
import time
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from esm.clusters import cluster_connection, secret_box
from esm.collect.jobs import JOBS, Job, run_job
from esm.config import Settings
from esm.crypto import MasterKeyMissing
from esm.db.models import Cluster, Collector
from esm.es.client import ClusterConnection, ESClient
from esm.ingest.ingestor import Ingestor

log = structlog.get_logger("esm.collect")

# Jobs that keep running while a cluster is unreachable, so recovery is noticed quickly.
ALWAYS_RUN = frozenset({"identity", "health"})
UNREACHABLE_RETRY_SECONDS = 30
CONCURRENT_JOBS_PER_CLUSTER = 2


def fingerprint(cluster: Cluster) -> str:
    """Changes only when connection settings change (not when collection updates the cluster's status)."""
    parts = [
        *cluster.hosts,
        cluster.auth_type,
        cluster.credentials_enc or "",
        cluster.ca_pem or "",
        cluster.tls_mode,
        str(cluster.enabled),
        str(cluster.collector_id),
    ]
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


class ClusterRunner:
    def __init__(
        self, cluster_id: int, slug: str, conn: ClusterConnection, ingestor: Ingestor, ca_bundle: Path | None
    ) -> None:
        self.cluster_id = cluster_id
        self.slug = slug
        self._es = ESClient(conn, ca_bundle=ca_bundle)
        self._ingestor = ingestor
        self._slots = asyncio.Semaphore(CONCURRENT_JOBS_PER_CLUSTER)
        self._tasks: list[asyncio.Task[None]] = []

    def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._loop(job), name=f"collect:{self.slug}:{job.name}") for job in JOBS
        ]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await self._es.aclose()

    async def _loop(self, job: Job) -> None:
        await asyncio.sleep(job.first_delay + random.uniform(0, 1.5))  # noqa: S311 - jitter, not security
        while True:
            started = time.monotonic()
            try:
                ctx = await self._ingestor.job_context(self.cluster_id)
                if not ctx.reachable and job.name not in ALWAYS_RUN:
                    await asyncio.sleep(UNREACHABLE_RETRY_SECONDS)
                    continue
                async with self._slots:
                    item = await asyncio.wait_for(run_job(job, self._es, ctx), timeout=job.timeout)
                await self._ingestor.apply(self.cluster_id, item)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                try:
                    await self._ingestor.apply_error(self.cluster_id, job.name, exc)
                except Exception:
                    log.exception("collect.error_not_recorded", cluster=self.slug, job=job.name)
            wait = max(1.0, job.interval - (time.monotonic() - started))
            await asyncio.sleep(wait * random.uniform(0.97, 1.03))  # noqa: S311 - jitter, not security


class Scheduler:
    RELOAD_SECONDS = 15

    def __init__(
        self, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, ingestor: Ingestor
    ) -> None:
        self._sessionmaker = sessionmaker
        self._settings = settings
        self._ingestor = ingestor
        self._runners: dict[int, tuple[str, ClusterRunner]] = {}

    async def run(self, stop: asyncio.Event) -> None:
        try:
            while not stop.is_set():
                try:
                    await self._reconcile()
                except Exception:
                    log.exception("collect.reload_failed")
                try:
                    await asyncio.wait_for(stop.wait(), timeout=self.RELOAD_SECONDS)
                except TimeoutError:
                    pass
        finally:
            for _, runner in self._runners.values():
                await runner.stop()
            self._runners.clear()

    async def _reconcile(self) -> None:
        async with self._sessionmaker() as db:
            clusters = list(
                await db.scalars(
                    select(Cluster)
                    .join(Collector)
                    .where(Cluster.enabled.is_(True), Collector.kind == "central")
                )
            )
        wanted = {c.id: c for c in clusters}
        for cluster_id in list(self._runners):
            cluster = wanted.get(cluster_id)
            if cluster is None or fingerprint(cluster) != self._runners[cluster_id][0]:
                _, runner = self._runners.pop(cluster_id)
                await runner.stop()
                log.info("collect.cluster_stopped", cluster=runner.slug)
        if not any(cid not in self._runners for cid in wanted):
            return
        try:
            box = secret_box(self._settings)
        except MasterKeyMissing as exc:
            log.error("collect.no_master_key", error=str(exc))
            return
        for cluster_id, cluster in wanted.items():
            if cluster_id in self._runners:
                continue
            try:
                conn = cluster_connection(cluster, box)
            except MasterKeyMissing as exc:
                log.error("collect.credentials_unreadable", cluster=cluster.slug, error=str(exc))
                continue
            runner = ClusterRunner(cluster.id, cluster.slug, conn, self._ingestor, self._settings.ca_bundle)
            runner.start()
            self._runners[cluster_id] = (fingerprint(cluster), runner)
            log.info("collect.cluster_started", cluster=cluster.slug)


async def collect_once(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    cluster_id: int,
    ingestor: Ingestor | None = None,
    only: set[str] | None = None,
) -> dict[str, Any]:
    """Run each job once, in dependency order, and apply the results (troubleshooting and tests)."""
    ingestor = ingestor or Ingestor(sessionmaker)
    async with sessionmaker() as db:
        cluster = await db.get(Cluster, cluster_id)
        if cluster is None:
            raise ValueError(f"no cluster with id {cluster_id}")
        conn = cluster_connection(cluster, secret_box(settings))
    results: dict[str, Any] = {}
    async with ESClient(conn, ca_bundle=settings.ca_bundle) as es:
        for job in sorted(JOBS, key=lambda j: j.first_delay):
            if only and job.name not in only:
                continue
            ctx = await ingestor.job_context(cluster_id)
            try:
                item = await asyncio.wait_for(run_job(job, es, ctx), timeout=job.timeout)
                events = await ingestor.apply(cluster_id, item)
                results[job.name] = {"ok": True, "events": events, "ms": item["duration_ms"]}
            except Exception as exc:
                await ingestor.apply_error(cluster_id, job.name, exc)
                results[job.name] = {"ok": False, "error": str(exc)}
    return results
