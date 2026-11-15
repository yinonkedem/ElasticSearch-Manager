"""Background worker. One replica leads (PostgreSQL advisory lock); extra replicas wait as hot standby."""

import asyncio
import signal
from pathlib import Path

import structlog
from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from esm.config import Settings
from esm.logs import configure_logging

log = structlog.get_logger("esm.worker")

LEADER_LOCK_KEY = 7_270_002
HEARTBEAT_SECONDS = 30
STANDBY_RETRY_SECONDS = 15


async def run_worker(settings: Settings) -> None:
    configure_logging(settings.log_level, settings.log_json)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)

    # No pooling: closing the connection ends the database session, which releases the leader lock.
    engine = create_async_engine(settings.database_url, poolclass=pool.NullPool)
    try:
        while not stop.is_set():
            try:
                await _lead_while_possible(engine, settings, stop)
            except Exception:
                log.exception("worker.error")
                await _sleep(stop, STANDBY_RETRY_SECONDS)
    finally:
        await engine.dispose()
    log.info("worker.stopped")


async def _lead_while_possible(engine: AsyncEngine, settings: Settings, stop: asyncio.Event) -> None:
    async with engine.connect() as conn:
        acquired = await conn.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": LEADER_LOCK_KEY})
        await conn.commit()
        if not acquired:
            log.info("worker.standby")
            _touch(settings.heartbeat_file)
            await _sleep(stop, STANDBY_RETRY_SECONDS)
            return

        log.info("worker.leader_acquired")
        while not stop.is_set():
            # M1: the per-cluster collection scheduler runs here while this replica is the leader.
            await conn.execute(text("SELECT 1"))
            await conn.commit()
            _touch(settings.heartbeat_file)
            await _sleep(stop, HEARTBEAT_SECONDS)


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
