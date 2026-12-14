"""The `esm` command: one image, several roles (api, worker, migrate) plus admin helpers."""

import asyncio
import json
import sys
from pathlib import Path

import click
import structlog

from esm import __version__
from esm.config import get_settings
from esm.logs import configure_logging

log = structlog.get_logger("esm.cli")


@click.group()
@click.version_option(__version__, prog_name="esm")
def main() -> None:
    """ES Manager command line."""


@main.command()
@click.option("--host", default=None, help="Listen address (default: ESM_HOST).")
@click.option("--port", default=None, type=int, help="Listen port (default: ESM_PORT).")
@click.option("--reload", is_flag=True, help="Restart on code changes (development only).")
def api(host: str | None, port: int | None, reload: bool) -> None:
    """Run the web portal and REST API."""
    import uvicorn

    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    uvicorn.run(
        "esm.main:create_app",
        factory=True,
        host=host or settings.host,
        port=port or settings.port,
        reload=reload,
        proxy_headers=True,
        forwarded_allow_ips=settings.forwarded_allow_ips,
        log_config=None,
        server_header=False,
    )


@main.command()
def worker() -> None:
    """Run the background worker (collection, change detection, advisor)."""
    from esm.worker import run_worker

    asyncio.run(run_worker(get_settings()))


@main.command()
@click.option(
    "--wait-for-db",
    default=0,
    type=int,
    metavar="SECONDS",
    help="Wait up to this long for PostgreSQL to accept connections.",
)
def migrate(wait_for_db: int) -> None:
    """Upgrade the database schema to this version, create the bootstrap admin if no users exist, and put the
    runbooks that come with ES Manager into a portal that has none (ESM_SEED_RUNBOOKS)."""
    from esm.db.migrate import ensure_bootstrap_admin, upgrade_to_head, wait_for_database

    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    if wait_for_db:
        wait_for_database(settings.database_url, wait_for_db)
    upgrade_to_head(settings.database_url)
    log.info("migrate.schema_ready")
    if settings.bootstrap_admin_username and settings.bootstrap_admin_password:
        created = asyncio.run(
            ensure_bootstrap_admin(
                settings.database_url,
                settings.bootstrap_admin_username,
                settings.bootstrap_admin_password.get_secret_value(),
            )
        )
        if created:
            log.info("migrate.bootstrap_admin_created", username=settings.bootstrap_admin_username)

    from esm.db.session import create_engine, create_sessionmaker
    from esm.portal import ensure_identity

    async def _identity() -> str:
        engine = create_engine(settings.database_url)
        try:
            async with create_sessionmaker(engine)() as db:
                portal_id = await ensure_identity(db, settings)
                await db.commit()
                return portal_id
        finally:
            await engine.dispose()

    log.info(
        "migrate.portal_ready", portal_id=asyncio.run(_identity()), environment=settings.portal_environment
    )

    if settings.seed_runbooks:
        from esm.runbook_import import seed_builtin

        async def _seed() -> dict[str, int] | None:
            engine = create_engine(settings.database_url)
            try:
                async with create_sessionmaker(engine)() as db:
                    out = await seed_builtin(db)
                    if out is None:
                        return None
                    return {"runbooks": len(out.runbooks), "files": len(out.files)}
            finally:
                await engine.dispose()

        seeded = asyncio.run(_seed())
        if seeded:
            log.info("migrate.runbooks_seeded", **seeded)


@main.command("create-admin")
@click.option("--username", required=True, help="Account to create, or to reset if it exists.")
@click.option("--password-stdin", is_flag=True, help="Read the password from standard input.")
def create_admin(username: str, password_stdin: bool) -> None:
    """Create a local admin, or reset an account's password and re-enable it (break-glass)."""
    from esm.auth.accounts import upsert_admin
    from esm.auth.passwords import password_problem
    from esm.db.session import create_engine, create_sessionmaker

    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    if password_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
    if problem := password_problem(password, settings.password_min_length):
        raise click.ClickException(problem)

    async def _run() -> None:
        engine = create_engine(settings.database_url)
        try:
            async with create_sessionmaker(engine)() as db:
                await upsert_admin(db, username, password)
                await db.commit()
        finally:
            await engine.dispose()

    asyncio.run(_run())
    click.echo(f"Admin '{username.strip().lower()}' is ready.")


@main.command("export-openapi")
@click.argument("output", type=click.Path(dir_okay=False, path_type=Path))
def export_openapi(output: Path) -> None:
    """Write the OpenAPI schema (input for the typed UI client)."""
    from esm.main import create_app

    app = create_app(get_settings().model_copy(update={"static_dir": None, "log_level": "WARNING"}))
    output.write_text(json.dumps(app.openapi(), indent=2) + "\n")
    click.echo(f"Wrote {output}")


@main.command("collect-once")
@click.option("--cluster", "slug", required=True, help="Short name of the cluster.")
@click.option("--job", "jobs", multiple=True, help="Run only these jobs (repeatable).")
def collect_once_command(slug: str, jobs: tuple[str, ...]) -> None:
    """Collect one cluster right now and print what each job did (troubleshooting)."""
    from sqlalchemy import select

    from esm.collect.scheduler import collect_once
    from esm.db.models import Cluster
    from esm.db.session import create_engine, create_sessionmaker

    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)

    async def _run() -> dict[str, object]:
        engine = create_engine(settings.database_url)
        try:
            sessionmaker = create_sessionmaker(engine)
            async with sessionmaker() as db:
                cluster_id = await db.scalar(select(Cluster.id).where(Cluster.slug == slug))
            if cluster_id is None:
                raise click.ClickException(f"No cluster named '{slug}'")
            return await collect_once(sessionmaker, settings, cluster_id, only=set(jobs) or None)
        finally:
            await engine.dispose()

    click.echo(json.dumps(asyncio.run(_run()), indent=2))


@main.command("rotate-key")
def rotate_key() -> None:
    """Re-encrypt stored credentials with the first key of ESM_MASTER_KEYS (after adding a new key)."""
    from sqlalchemy import select

    from esm.clusters import secret_box
    from esm.db.models import AppSetting, Cluster
    from esm.db.session import create_engine, create_sessionmaker

    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    box = secret_box(settings)

    async def _run() -> int:
        engine = create_engine(settings.database_url)
        count = 0
        try:
            async with create_sessionmaker(engine)() as db:
                for cluster in await db.scalars(select(Cluster)):
                    if cluster.credentials_enc:
                        cluster.credentials_enc = box.rotate(cluster.credentials_enc)
                        count += 1
                    if cluster.sample_credentials_enc:  # the sample viewer's account
                        cluster.sample_credentials_enc = box.rotate(cluster.sample_credentials_enc)
                        count += 1
                telemetry = await db.get(AppSetting, "telemetry")
                if telemetry and telemetry.value.get("credentials_enc"):
                    telemetry.value = {
                        **telemetry.value,
                        "credentials_enc": box.rotate(telemetry.value["credentials_enc"]),
                    }
                    count += 1
                await db.commit()
        finally:
            await engine.dispose()
        return count

    click.echo(f"Re-encrypted {asyncio.run(_run())} stored credential(s) with the first key.")


@main.command()
def housekeeping() -> None:
    """Remove history past its retention now (the worker also does this every day)."""
    from esm.db.session import create_engine, create_sessionmaker
    from esm.housekeeping import run_housekeeping

    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)

    async def _run() -> dict[str, int]:
        engine = create_engine(settings.database_url)
        try:
            return await run_housekeeping(create_sessionmaker(engine), settings)
        finally:
            await engine.dispose()

    click.echo(json.dumps(asyncio.run(_run()), indent=2))
