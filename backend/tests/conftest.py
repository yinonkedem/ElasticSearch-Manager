"""Shared fixtures. Integration tests need PostgreSQL: `make dev-db` (or ESM_TEST_DATABASE_URL)."""

import asyncio
import os
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from typing import Any

import asyncpg
import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.engine import URL, make_url

from esm.auth.passwords import hash_password
from esm.config import Settings
from esm.crypto import generate_key
from esm.db.migrate import upgrade_to_head
from esm.db.models import User
from esm.main import create_app

ADMIN_DSN = os.environ.get("ESM_TEST_DATABASE_URL", "postgresql+asyncpg://esm:esm@localhost:5432/postgres")
DEFAULT_PASSWORD = "correct-horse-battery"
MASTER_KEY = generate_key()


def _connect_args(url: URL) -> dict[str, Any]:
    return {
        "host": url.host,
        "port": url.port or 5432,
        "user": url.username,
        "password": url.password,
        "database": url.database,
    }


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """A throw-away database migrated to head, dropped at the end of the test session."""
    admin = make_url(ADMIN_DSN)
    name = f"esm_test_{secrets.token_hex(4)}"

    async def run(sql: str) -> None:
        conn = await asyncpg.connect(**_connect_args(admin), timeout=5)
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    try:
        asyncio.run(run(f'CREATE DATABASE "{name}"'))
    except (OSError, asyncpg.PostgresError, TimeoutError) as exc:
        pytest.skip(f"PostgreSQL not reachable ({exc}); start it with `make dev-db`")
    url = admin.set(database=name).render_as_string(hide_password=False)
    upgrade_to_head(url)
    yield url
    asyncio.run(run(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


@pytest.fixture
def settings(database_url: str) -> Settings:
    return Settings(
        _env_file=None,  # the tests do not depend on a developer's backend/.env
        database_url=database_url,
        secure_cookies=False,
        log_json=False,
        log_level="WARNING",
        login_max_failures=3,
        master_keys=MASTER_KEY,
    )


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.execute(
                text(
                    "TRUNCATE users, sessions, portal_audit, app_settings, clusters, mapping_blobs, "
                    "projects, guides, guide_images, automations, runbooks, runbook_files, "
                    "runbook_revisions, runbook_values RESTART IDENTITY CASCADE"
                )
            )
            await conn.execute(text("DELETE FROM environments WHERE slug NOT IN ('prod', 'test', 'dev')"))
        yield app


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as c:
        yield c


MakeUser = Callable[..., Awaitable[int]]


@pytest.fixture
def make_user(app: FastAPI) -> MakeUser:
    async def _make(
        username: str,
        *,
        password: str = DEFAULT_PASSWORD,
        roles: tuple[str, ...] = ("admin",),
        disabled: bool = False,
    ) -> int:
        async with app.state.sessionmaker() as db:
            user = User(
                username=username, password_hash=hash_password(password), roles=list(roles), disabled=disabled
            )
            db.add(user)
            await db.commit()
            return user.id

    return _make


Login = Callable[..., Awaitable[str]]


@pytest.fixture
def login(client: httpx.AsyncClient) -> Login:
    """Sign in and return the CSRF token (the session cookie stays in the client)."""

    async def _login(username: str, password: str = DEFAULT_PASSWORD) -> str:
        response = await client.post("/api/auth/login", json={"username": username, "password": password})
        assert response.status_code == 200, response.text
        token: str = response.json()["csrf_token"]
        return token

    return _login
