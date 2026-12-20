"""Background worker. One replica leads (PostgreSQL advisory lock) and runs collection; extra replicas
wait as hot standby and take over within seconds if the leader stops."""

import asyncio
import signal
from pathlib import Path

import structlog
from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from esm.advisor.engine import run_advisor
from esm.advisor.notify import notify
from esm.audit.tail import run_forever as read_audit_logs
from esm.collect.scheduler import Scheduler
from esm.config import Settings
from esm.db.session import create_engine, create_sessionmaker
from esm.housekeeping import run_housekeeping
from esm.ingest.ingestor import Ingestor
from esm.logs import configure_logging
from esm.onboarding.service import verify_pending
from esm.telemetry.config import TelemetrySink

log = structlog.get_logger("esm.worker")

LEADER_LOCK_KEY = 7_270_002
HEARTBEAT_SECONDS = 30
STANDBY_RETRY_SECONDS = 15
HOUSEKEEPING_FIRST_DELAY_SECONDS = 600
HOUSEKEEPING_INTERVAL_SECONDS = 86_400
# Requests whose plan was applied or exported as a script: checked until everything is on the cluster.
VERIFY_FIRST_DELAY_SECONDS = 60
VERIFY_INTERVAL_SECONDS = 300
# Security audit logs (who did what): read once a minute, after collection has started.
AUDIT_FIRST_DELAY_SECONDS = 20
AUDIT_INTERVAL_SECONDS = 60
# Advisor: every rule on what collection stored, after the first full collection (templates: 15 min).
ADVISOR_FIRST_DELAY_SECONDS = 120
ADVISOR_INTERVAL_SECONDS = 900


async def run_worker(settings: Settings) -> None:
    configure_logging(settings.log_level, settings.log_json)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    # No pooling: closing the connection ends the database session, which releases the leader lock.
    lock_engine = create_async_engine(settings.database_url, poolclass=pool.NullPool)
    try:
        while not stop.is_set():
            try:
                await _lead_while_possible(lock_engine, settings, stop)
            except Exception:
                log.exception("worker.error")
                await _sleep(stop, STANDBY_RETRY_SECONDS)
    finally:
        await lock_engine.dispose()
    log.info("worker.stopped")


async def _lead_while_possible(lock_engine: AsyncEngine, settings: Settings, stop: asyncio.Event) -> None:
    async with lock_engine.connect() as conn:
        acquired = await conn.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": LEADER_LOCK_KEY})
        await conn.commit()
        if not acquired:
            log.info("worker.standby")
            _touch(settings.heartbeat_file)
            await _sleep(stop, STANDBY_RETRY_SECONDS)
            return

        log.info("worker.leader_acquired")
        engine = create_engine(settings.database_url)
        sessionmaker = create_sessionmaker(engine)
        telemetry = TelemetrySink(sessionmaker, settings)
        scheduler = Scheduler(sessionmaker, settings, Ingestor(sessionmaker, telemetry))
        collecting = asyncio.create_task(scheduler.run(stop), name="scheduler")
        cleaning = asyncio.create_task(_housekeeping_loop(sessionmaker, settings, stop), name="housekeeping")
        # On demand nothing runs by itself but the health check: the advisor runs on its Check now button
        # (it reads only what the scans stored), and a setup is checked on the cluster by its Check button.
        automatic = settings.collection == "automatic"
        verifying = asyncio.create_task(
            _verification_loop(sessionmaker, settings, stop) if automatic else stop.wait(),
            name="verification",
        )
        # On demand, the audit logs are read by the audit scan of each cluster (esm.collect.scheduler).
        auditing = asyncio.create_task(
            _audit_loop(sessionmaker, settings, stop) if automatic else stop.wait(),
            name="audit",
        )
        advising = asyncio.create_task(
            _advisor_loop(sessionmaker, settings, stop) if automatic else stop.wait(), name="advisor"
        )
        try:
            while not stop.is_set() and not collecting.done():
                await conn.execute(text("SELECT 1"))  # keeps the lock's session alive and checks it
                await conn.commit()
                _touch(settings.heartbeat_file)
                await _sleep(stop, HEARTBEAT_SECONDS)
        finally:
            collecting.cancel()
            cleaning.cancel()
            verifying.cancel()
            auditing.cancel()
            advising.cancel()
            await asyncio.gather(collecting, cleaning, verifying, auditing, advising, return_exceptions=True)
            await telemetry.aclose()
            await engine.dispose()


async def _housekeeping_loop(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, stop: asyncio.Event
) -> None:
    await _sleep(stop, HOUSEKEEPING_FIRST_DELAY_SECONDS)
    while not stop.is_set():
        try:
            await run_housekeeping(sessionmaker, settings)
        except Exception:
            log.exception("housekeeping.failed")
        await _sleep(stop, HOUSEKEEPING_INTERVAL_SECONDS)


async def _verification_loop(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, stop: asyncio.Event
) -> None:
    await _sleep(stop, VERIFY_FIRST_DELAY_SECONDS)
    while not stop.is_set():
        try:
            if done := await verify_pending(sessionmaker, settings):
                log.info("onboarding.verified", requests=done)
        except Exception:
            log.exception("onboarding.verify_loop_failed")
        await _sleep(stop, VERIFY_INTERVAL_SECONDS)


async def _audit_loop(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, stop: asyncio.Event
) -> None:
    await _sleep(stop, AUDIT_FIRST_DELAY_SECONDS)
    await read_audit_logs(sessionmaker, settings, stop, AUDIT_INTERVAL_SECONDS)


async def _advisor_loop(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, stop: asyncio.Event
) -> None:
    await _sleep(stop, ADVISOR_FIRST_DELAY_SECONDS)
    while not stop.is_set():
        try:
            await run_advisor(sessionmaker)
            if told := await notify(sessionmaker, settings):
                log.info("advisor.notified", findings=told)
        except Exception:
            log.exception("advisor.failed")
        await _sleep(stop, ADVISOR_INTERVAL_SECONDS)


def _touch(path: Path) -> None:
    try:
        path.touch()
    except OSError as exc:
        log.warning("worker.heartbeat_failed", path=str(path), error=str(exc))


async def _sleep(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass
