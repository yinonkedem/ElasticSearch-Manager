from datetime import UTC, datetime, timedelta

import httpx
from fastapi import FastAPI
from sqlalchemy import func, select

from esm.config import Settings
from esm.db.models import (
    ChangeEvent,
    Cluster,
    ClusterState,
    Collector,
    Environment,
    EsIndex,
    GuideImage,
    MappingBlob,
    UserSession,
)
from esm.housekeeping import run_housekeeping
from esm.ingest.context import IngestContext
from esm.ingest.indices import _store_mapping
from esm.main import create_app
from esm.portal import ensure_identity
from tests.conftest import Login, MakeUser


async def _public_portal(settings: Settings) -> dict[str, str | None]:
    portal_app = create_app(settings)
    async with portal_app.router.lifespan_context(portal_app):
        transport = httpx.ASGITransport(app=portal_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.get("/api/portal")  # no sign-in needed
    assert response.status_code == 200
    body: dict[str, str | None] = response.json()
    return body


async def _cluster(app: FastAPI, slug: str) -> Cluster:
    async with app.state.sessionmaker() as db:
        env = await db.scalar(select(Environment).where(Environment.slug == "dev"))
        central = await db.scalar(select(Collector).where(Collector.kind == "central"))
        assert env and central
        cluster = Cluster(
            environment_id=env.id, collector_id=central.id, slug=slug, name=slug, hosts=["https://x:9200"]
        )
        db.add(cluster)
        await db.commit()
        return cluster


async def test_portal_shows_its_environment_before_sign_in(settings: Settings) -> None:
    body = await _public_portal(
        settings.model_copy(
            update={"portal_environment": "prod", "portal_name": "Production", "portal_color": "#b42318"}
        )
    )
    assert body == {
        "name": "Production",
        "environment": "prod",
        "color": "#b42318",
        "directory_sign_in": False,
    }


async def test_portal_without_environment_has_no_banner(settings: Settings) -> None:
    assert await _public_portal(settings) == {
        "name": None,
        "environment": None,
        "color": "#52514e",
        "directory_sign_in": False,
    }


async def test_invalid_banner_color_falls_back(settings: Settings) -> None:
    body = await _public_portal(settings.model_copy(update={"portal_color": "red; background:url(x)"}))
    assert body["color"] == "#52514e"


async def test_portal_id_is_created_once(
    app: FastAPI, settings: Settings, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    async with app.state.sessionmaker() as db:
        first = await ensure_identity(db, settings)
        await db.commit()
        assert await ensure_identity(db, settings) == first
    await make_user("someone", roles=("viewer",))
    await login("someone")
    assert (await client.get("/api/system/info")).json()["portal_id"] == first


async def test_portal_environment_is_created_if_missing(app: FastAPI, settings: Settings) -> None:
    async with app.state.sessionmaker() as db:
        await ensure_identity(db, settings.model_copy(update={"portal_environment": "preprod"}))
        await db.commit()
        env = await db.scalar(select(Environment).where(Environment.slug == "preprod"))
        assert env is not None and env.name == "Preprod"
        await db.delete(env)  # environments are not reset between tests
        await db.commit()


async def test_housekeeping_removes_only_expired_history(
    app: FastAPI, settings: Settings, make_user: MakeUser
) -> None:
    user_id = await make_user("someone")
    cluster = await _cluster(app, "hk")
    now = datetime.now(UTC)
    old, recent = now - timedelta(days=500), now - timedelta(days=2)
    async with app.state.sessionmaker() as db:
        db.add_all(
            [
                UserSession(
                    id="expired", user_id=user_id, csrf_token="t", expires_at=now - timedelta(hours=1)
                ),
                UserSession(id="valid", user_id=user_id, csrf_token="t", expires_at=now + timedelta(hours=1)),
                EsIndex(cluster_id=cluster.id, uuid="gone-long-ago", name="a", deleted_at=old),
                EsIndex(cluster_id=cluster.id, uuid="gone-recently", name="b", deleted_at=recent),
                EsIndex(cluster_id=cluster.id, uuid="alive", name="c", mapping_hash="used"),
                MappingBlob(hash="used", body={}, field_count=0, last_stored_at=old),
                MappingBlob(hash="unused", body={}, field_count=0, last_stored_at=old),
                MappingBlob(hash="unused-but-recent", body={}, field_count=0, last_stored_at=recent),
                # A picture of a guide never saved, and one being written now.
                GuideImage(
                    filename="old.png",
                    content_type="image/png",
                    data=b"x",
                    created_at=now - timedelta(days=8),
                ),
                GuideImage(filename="new.png", content_type="image/png", data=b"x", created_at=recent),
                ChangeEvent(
                    cluster_id=cluster.id,
                    ts=old,
                    kind="index.created",
                    object_kind="index",
                    object_name="a",
                    summary="old",
                ),
                ChangeEvent(
                    cluster_id=cluster.id,
                    ts=recent,
                    kind="index.created",
                    object_kind="index",
                    object_name="b",
                    summary="recent",
                ),
            ]
        )
        await db.commit()

    removed = await run_housekeeping(app.state.sessionmaker, settings)
    assert removed["expired_sessions"] == 1
    assert removed["deleted_indices"] == 1
    assert removed["old_change_events"] == 1
    assert removed["unused_mappings"] == 1
    assert removed["unsaved_guide_pictures"] == 1
    async with app.state.sessionmaker() as db:
        assert set(await db.scalars(select(UserSession.id))) == {"valid"}
        assert set(await db.scalars(select(EsIndex.uuid))) == {"gone-recently", "alive"}
        assert await db.scalar(select(func.count()).select_from(ChangeEvent)) == 1
        assert set(await db.scalars(select(MappingBlob.hash))) == {"used", "unused-but-recent"}
        assert set(await db.scalars(select(GuideImage.filename))) == {"new.png"}


async def test_storing_a_mapping_again_keeps_it_from_housekeeping(app: FastAPI, settings: Settings) -> None:
    """A new index may adopt a mapping no index used for weeks: storing it refreshes the old copy."""
    cluster = await _cluster(app, "reuse")
    mapping = {"properties": {"message": {"type": "text"}}}

    async def collect() -> str:  # each collection applies its items in a new context and transaction
        async with app.state.sessionmaker() as db:
            state = ClusterState(cluster_id=cluster.id)
            ctx = IngestContext(db=db, cluster=cluster, state=state, now=datetime.now(UTC))
            digest, _ = await _store_mapping(ctx, mapping)
            await db.commit()
            return digest

    digest = await collect()
    async with app.state.sessionmaker() as db:
        blob = await db.get(MappingBlob, digest)
        assert blob is not None
        blob.last_stored_at = datetime.now(UTC) - timedelta(days=90)  # unused for 90 days
        await db.commit()
    await collect()  # a new index uses it again

    assert (await run_housekeeping(app.state.sessionmaker, settings))["unused_mappings"] == 0
