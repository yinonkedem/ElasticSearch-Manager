"""Runs collection jobs for every enabled cluster assigned to the central collector."""

import asyncio
import hashlib
import random
import time
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from esm.audit.tail import AuditReader
from esm.clusters import cluster_connection, secret_box
from esm.collect.jobs import JOBS, Job, run_job
from esm.config import Settings
from esm.crypto import MasterKeyMissing
from esm.db.models import Cluster, ClusterScan, Collector
from esm.es.client import ClusterConnection, ESClient
from esm.ingest.ingestor import Ingestor

log = structlog.get_logger("esm.collect")

# Jobs that keep running while a cluster is unreachable, so recovery is noticed quickly.
ALWAYS_RUN = frozenset({"identity", "health"})
UNREACHABLE_RETRY_SECONDS = 30
CONCURRENT_JOBS_PER_CLUSTER = 2
# On demand (the default, Settings.collection): the portal reads a cluster when someone scans it, and on its
# own only the cluster's health, this often. Identity (version, nodes, what the account may read) is read once
# when collection of the cluster starts.
ON_DEMAND_HEALTH_SECONDS = 300
ON_DEMAND_AT_START = frozenset({"identity", "health"})
# What each scan button reads (jobs, in this order). "audit" reads the security audit logs stored on the
# cluster (esm.audit.tail), which are not a job.
SCANS: dict[str, tuple[str, ...]] = {
    "health": ("health", "shards"),
    "nodes": ("identity", "nodes"),
    "indices": ("metadata", "indices", "shards"),
    "objects": ("objects",),
    "security": ("security",),
    "components": ("components",),
    "usage": ("usage",),
    "audit": (),
}
# Scan everything: all but field usage (the heaviest) and the audit logs (their own button).
EVERYTHING = ("health", "nodes", "indices", "objects", "security", "components")
SCAN_POLL_SECONDS = 2
SCAN_TIMEOUT = timedelta(minutes=10)
JOB_ORDER = {job.name: job.first_delay for job in JOBS}

ScanDone = Callable[[int, dict[str, Any]], Coroutine[Any, Any, None]]


def scan_jobs(kinds: list[str] | tuple[str, ...]) -> list[str]:
    """The jobs of these scans, each once, in the order they depend on each other (identity first)."""
    jobs = {job for kind in kinds for job in SCANS.get(kind, ())}
    return sorted(jobs, key=lambda name: JOB_ORDER[name])


@dataclass
class _Scan:
    id: int
    queue: list[str]  # the jobs still to run, one after another, so a scan adds little load at a time
    on_done: ScanDone
    woken: float = 0.0  # monotonic: when the job at the head of the queue was asked to run
    results: dict[str, Any] = field(default_factory=dict)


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
        self,
        cluster_id: int,
        slug: str,
        conn: ClusterConnection,
        ingestor: Ingestor,
        ca_bundle: Path | None,
        automatic: bool = True,
    ) -> None:
        self.cluster_id = cluster_id
        self.automatic = automatic
        self.slug = slug
        self._es = ESClient(conn, ca_bundle=ca_bundle)
        self._ingestor = ingestor
        self._slots = asyncio.Semaphore(CONCURRENT_JOBS_PER_CLUSTER)
        self._tasks: list[asyncio.Task[None]] = []
        self._wake = {job.name: asyncio.Event() for job in JOBS}
        self._scan: _Scan | None = None
        self._finishing: set[asyncio.Task[None]] = set()

    def start(self) -> None:
        self._tasks = [
            asyncio.create_task(self._loop(job), name=f"collect:{self.slug}:{job.name}") for job in JOBS
        ]

    async def stop(self) -> int | None:
        """Stop collecting; returns the scan that was running, if any (it cannot finish now)."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        await asyncio.gather(*self._finishing, return_exceptions=True)
        await self._es.aclose()
        scan, self._scan = self._scan, None
        return scan.id if scan else None

    def scan(self, scan_id: int, jobs: list[str], on_done: ScanDone) -> None:
        """Run these jobs now, one after another (each right after its current run, if one is under way)."""
        self._scan = _Scan(scan_id, list(jobs), on_done)
        self._next()

    def _next(self) -> None:
        scan = self._scan
        if scan is None:
            return
        if scan.queue:
            scan.woken = time.monotonic()
            self._wake[scan.queue[0]].set()
            return
        self._scan = None
        task = asyncio.create_task(scan.on_done(scan.id, scan.results), name=f"scan:{self.slug}:{scan.id}")
        self._finishing.add(task)
        task.add_done_callback(self._finishing.discard)

    def _report(self, job: str, started: float, result: dict[str, Any]) -> None:
        scan = self._scan
        if scan is None or not scan.queue or scan.queue[0] != job or started < scan.woken:
            return
        scan.queue.pop(0)
        scan.results[job] = result
        self._next()

    def _first_wait(self, job: Job) -> float | None:
        if self.automatic or job.name in ON_DEMAND_AT_START:
            return job.first_delay + random.uniform(0, 1.5)  # noqa: S311 - jitter, not security
        return None

    def _next_wait(self, job: Job, elapsed: float) -> float | None:
        """Seconds until the job runs again by itself; None: only when a scan asks for it."""
        if self.automatic:
            return max(1.0, job.interval - elapsed) * random.uniform(0.97, 1.03)  # noqa: S311 - jitter
        if job.name == "health":
            return max(1.0, ON_DEMAND_HEALTH_SECONDS - elapsed) * random.uniform(0.97, 1.03)  # noqa: S311
        return None

    async def _sleep(self, job: str, seconds: float | None) -> None:
        """Wait for the next run: the given time (None: no limit), or until a scan wakes the job."""
        wake = self._wake[job]
        try:
            await asyncio.wait_for(wake.wait(), timeout=seconds)
        except TimeoutError:
            pass
        wake.clear()

    async def _loop(self, job: Job) -> None:
        await self._sleep(job.name, self._first_wait(job))
        while True:
            started = time.monotonic()
            try:
                ctx = await self._ingestor.job_context(self.cluster_id)
                if not ctx.reachable and job.name not in ALWAYS_RUN:
                    self._report(job.name, started, {"ok": False, "error": "the cluster is unreachable"})
                    retry = UNREACHABLE_RETRY_SECONDS if self.automatic else None
                    await self._sleep(job.name, retry)
                    continue
                async with self._slots:
                    item = await asyncio.wait_for(run_job(job, self._es, ctx), timeout=job.timeout)
                await self._ingestor.apply(self.cluster_id, item)
                self._report(job.name, started, {"ok": True, "ms": item.get("duration_ms")})
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._report(
                    job.name, started, {"ok": False, "error": (str(exc) or type(exc).__name__)[:300]}
                )
                try:
                    await self._ingestor.apply_error(self.cluster_id, job.name, exc)
                except Exception:
                    log.exception("collect.error_not_recorded", cluster=self.slug, job=job.name)
            await self._sleep(job.name, self._next_wait(job, time.monotonic() - started))


class Scheduler:
    RELOAD_SECONDS = 15

    def __init__(
        self, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, ingestor: Ingestor
    ) -> None:
        self._sessionmaker = sessionmaker
        self._settings = settings
        self._ingestor = ingestor
        self._runners: dict[int, tuple[str, ClusterRunner]] = {}
        self._automatic = settings.collection == "automatic"
        self._audit: AuditReader | None = None
        self._scan_clusters: dict[int, int] = {}  # scan id -> cluster id, while it runs
        self._audit_scans: dict[int, bool] = {}  # scan id -> also read the audit logs when its jobs are done

    async def run(self, stop: asyncio.Event) -> None:
        try:
            await self._end_scans(None, "The worker restarted before the scan finished.")
        except Exception:
            log.exception("collect.scans_not_cleared")
        reloaded = 0.0
        try:
            while not stop.is_set():
                if time.monotonic() - reloaded >= self.RELOAD_SECONDS:
                    reloaded = time.monotonic()
                    try:
                        await self._reconcile()
                    except Exception:
                        log.exception("collect.reload_failed")
                try:
                    await self._scans()
                except Exception:
                    log.exception("collect.scans_failed")
                try:
                    await asyncio.wait_for(stop.wait(), timeout=SCAN_POLL_SECONDS)
                except TimeoutError:
                    pass
        finally:
            for _, runner in self._runners.values():
                await runner.stop()
            self._runners.clear()

    async def _scans(self) -> None:
        """Start the scans asked for; end the ones that took too long or have no cluster to scan."""
        now = datetime.now(UTC)
        async with self._sessionmaker() as db:
            for scan in await db.scalars(
                select(ClusterScan).where(ClusterScan.status.in_(("requested", "running"))).with_for_update()
            ):
                runner = self._runners.get(scan.cluster_id)
                if now - (scan.started_at or scan.requested_at) > SCAN_TIMEOUT:
                    scan.status, scan.finished_at = "failed", now
                    scan.error = "The scan did not finish in 10 minutes."
                elif scan.status == "requested" and runner is not None:
                    scan.status, scan.started_at = "running", now
                    kinds = list(scan.kinds or EVERYTHING)
                    self._scan_clusters[scan.id] = scan.cluster_id
                    self._audit_scans[scan.id] = "audit" in kinds
                    runner[1].scan(scan.id, scan_jobs(kinds), self._scan_done)
                    log.info("collect.scan_started", cluster=runner[1].slug, scan=scan.id, kinds=kinds)
                elif scan.status == "requested" and now - scan.requested_at > timedelta(seconds=30):
                    scan.status, scan.finished_at = "failed", now
                    scan.error = "The worker does not collect this cluster."
            await db.commit()

    async def _scan_done(self, scan_id: int, results: dict[str, Any]) -> None:
        cluster_id = self._scan_clusters.pop(scan_id, None)
        if self._audit_scans.pop(scan_id, False) and cluster_id is not None:
            results["audit"] = await self._read_audit(cluster_id)
        failed = sorted(name for name, result in results.items() if not result.get("ok"))
        async with self._sessionmaker() as db:
            scan = await db.get(ClusterScan, scan_id)
            if scan is None or scan.status != "running":
                return
            scan.status, scan.finished_at, scan.jobs = "done", datetime.now(UTC), results
            scan.error = "Some jobs failed: " + ", ".join(failed) if failed else None
            await db.commit()
        log.info("collect.scan_done", scan=scan_id, failed=failed)

    async def _read_audit(self, cluster_id: int) -> dict[str, Any]:
        """The audit scan: read what is new in the audit data streams stored on this cluster."""
        if self._audit is None:
            self._audit = AuditReader(self._sessionmaker, self._settings)
        try:
            read = await self._audit.run(cluster_id=cluster_id)
        except Exception as exc:
            log.exception("collect.audit_scan_failed", cluster=cluster_id)
            return {"ok": False, "error": (str(exc) or type(exc).__name__)[:300]}
        if not read:
            return {"ok": False, "error": "No audit log source is set up on this cluster (Admin → Audit)."}
        errors = [str(r.get("error")) for r in read.values() if not r.get("ok")]
        if errors:
            return {"ok": False, "error": "; ".join(errors)[:300]}
        caught_up = all(r.get("caught_up") for r in read.values())
        return {"ok": True, "caught_up": caught_up}

    async def _end_scans(self, scan_ids: list[int] | None, reason: str) -> None:
        """Mark open scans failed: the given ones, or every running one (None)."""
        query = update(ClusterScan).where(ClusterScan.status == "running")
        if scan_ids is not None:
            if not scan_ids:
                return
            query = query.where(ClusterScan.id.in_(scan_ids))
        async with self._sessionmaker() as db:
            await db.execute(query.values(status="failed", finished_at=datetime.now(UTC), error=reason))
            await db.commit()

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
        stopped: list[int] = []
        for cluster_id in list(self._runners):
            cluster = wanted.get(cluster_id)
            if cluster is None or fingerprint(cluster) != self._runners[cluster_id][0]:
                _, runner = self._runners.pop(cluster_id)
                scan_id = await runner.stop()
                if scan_id is not None:
                    stopped.append(scan_id)
                log.info("collect.cluster_stopped", cluster=runner.slug)
        await self._end_scans(stopped, "The cluster's connection changed during the scan: scan again.")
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
            runner = ClusterRunner(
                cluster.id, cluster.slug, conn, self._ingestor, self._settings.ca_bundle, self._automatic
            )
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
