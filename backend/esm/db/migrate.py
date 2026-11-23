"""Schema migrations (Alembic) and first-run bootstrap, used by `esm migrate` and the readiness probe."""

import asyncio
import time
from importlib.resources import files

import asyncpg
import structlog
from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import func, select
from sqlalchemy.engine import Connection, make_url
from sqlalchemy.ext.asyncio import AsyncConnection

from esm.auth.passwords import hash_password
from esm.auth.rbac import ADMIN
from esm.db.models import User
from esm.db.session import create_engine, create_sessionmaker

log = structlog.get_logger("esm.migrate")


def alembic_config(database_url: str) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(files("esm") / "migrations"))
    # Passed as an attribute, not an ini option: ini interpolation breaks on '%' in passwords.
    cfg.attributes["database_url"] = database_url
    return cfg


def head_revision() -> str | None:
    script = ScriptDirectory.from_config(alembic_config("postgresql+asyncpg://unused"))
    return script.get_current_head()


async def current_revision(conn: AsyncConnection) -> str | None:
    def _current(sync_conn: Connection) -> str | None:
        return MigrationContext.configure(sync_conn).get_current_revision()

    return await conn.run_sync(_current)


def upgrade_to_head(database_url: str) -> None:
    command.upgrade(alembic_config(database_url), "head")


def wait_for_database(database_url: str, timeout_seconds: int) -> None:
    """Block until PostgreSQL accepts connections (it may still be starting, or failing over)."""
    url = make_url(database_url)
    deadline = time.monotonic() + timeout_seconds

    async def _try() -> None:
        conn = await asyncpg.connect(
            host=url.host,
            port=url.port or 5432,
            user=url.username,
            password=url.password,
            database=url.database,
            timeout=5,
            ssl=url.query.get("ssl"),  # as the portal connects (None: PGSSLMODE, else "prefer")
        )
        await conn.close()

    while True:
        try:
            asyncio.run(_try())
            return
        except (OSError, asyncpg.PostgresError, TimeoutError) as exc:
            if time.monotonic() >= deadline:
                raise RuntimeError(f"database not reachable after {timeout_seconds}s: {exc}") from exc
            log.info("migrate.waiting_for_database", error=str(exc))
            time.sleep(3)


async def ensure_bootstrap_admin(database_url: str, username: str, password: str) -> bool:
    """Create the first admin account, but only while no users exist. Returns True if created."""
    engine = create_engine(database_url)
    try:
        async with create_sessionmaker(engine)() as db:
            if await db.scalar(select(func.count()).select_from(User)):
                return False
            db.add(
                User(
                    username=username.strip().lower(),
                    display_name="Administrator",
                    password_hash=hash_password(password),
                    roles=[ADMIN],
                )
            )
            await db.commit()
            return True
    finally:
        await engine.dispose()
