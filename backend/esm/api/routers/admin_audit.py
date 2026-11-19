"""Admin: where each cluster's security audit logs are (audit sources), and reading them."""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from esm.api.deps import AdminUser, AppSettings, DbSession, client_ip
from esm.api.routers.admin_inventory import _box
from esm.audit.check import check
from esm.audit.tail import DEFAULT_PATTERN, SETTLE_MS
from esm.clusters import cluster_connection
from esm.db.models import AuditSource, Cluster
from esm.es.client import ESClient, ESError, ESUnavailable
from esm.i18n import t
from esm.portal_audit import record
from esm.telemetry.config import SETTING as TELEMETRY_SETTING
from esm.telemetry.config import load_setting, save_setting

router = APIRouter(prefix="/api/admin/audit", tags=["admin"])

# Where removed sources had read to, per cluster and pattern: a new source on the same stream starts no
# earlier, so the same time is never counted twice.
READ_UNTIL = "audit_read_until"
PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._*,:-]{0,299}$"
Profile = Literal["auto", "raw", "ecs"]


class SourceTest(BaseModel):
    cluster_id: int
    pattern: str = Field(default=DEFAULT_PATTERN, pattern=PATTERN)
    profile: Profile = "auto"


class SourceIn(SourceTest):
    # How much of the stream's history to read first (0 = only from now on).
    history_days: int = Field(default=1, ge=0, le=90)


class SourceUpdate(BaseModel):
    enabled: bool | None = None
    profile: Profile | None = None


class SeenCluster(BaseModel):
    id: int
    name: str
    seen_at: datetime | None  # when its events were last read
    since: datetime | None = None  # its oldest audit event read: who-did-what starts here


class SourceOut(BaseModel):
    id: int
    cluster_id: int
    cluster: str
    pattern: str
    profile: str
    detected_profile: str | None
    enabled: bool
    status: str
    status_message: str | None
    started_at: datetime
    read_until: datetime  # everything that reached the stream before this has been read
    last_run_at: datetime | None
    last_event_at: datetime | None
    lag_seconds: int | None
    clusters: list[SeenCluster]
    unknown_clusters: dict[str, int]
    stats: dict[str, Any]


class SourcesOut(BaseModel):
    telemetry: bool  # the store the results go to is set up
    sources: list[SourceOut]
    uncovered: list[SeenCluster]  # registered clusters no source has events of


def _ms(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000, UTC)


def _out(source: AuditSource, clusters: dict[int, Cluster]) -> SourceOut:
    stats = source.stats or {}
    seen = [
        SeenCluster(
            id=int(cid),
            name=clusters[int(cid)].name,
            seen_at=datetime.fromisoformat(entry["seen_at"]) if entry.get("seen_at") else None,
            since=datetime.fromisoformat(entry["from"]) if entry.get("from") else None,
        )
        for cid, entry in (stats.get("clusters") or {}).items()
        if int(cid) in clusters and isinstance(entry, dict)
    ]
    host = clusters.get(source.cluster_id)
    return SourceOut(
        id=source.id,
        cluster_id=source.cluster_id,
        cluster=host.name if host else "?",
        pattern=source.pattern,
        profile=source.profile,
        detected_profile=source.detected_profile,
        enabled=source.enabled,
        status=source.status,
        status_message=source.status_message,
        started_at=_ms(source.started_ms),
        read_until=_ms(source.cursor_ms),
        last_run_at=source.last_run_at,
        last_event_at=source.last_event_at,
        lag_seconds=stats.get("lag_seconds"),
        clusters=sorted(seen, key=lambda c: c.name),
        unknown_clusters=stats.get("unknown_clusters") or {},
        stats={k: v for k, v in stats.items() if k not in ("clusters", "unknown_clusters")},
    )


async def _cluster(db: DbSession, cluster_id: int) -> Cluster:
    cluster = await db.get(Cluster, cluster_id)
    if cluster is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Cluster not found"))
    return cluster


async def _source(db: DbSession, source_id: int) -> AuditSource:
    source = await db.get(AuditSource, source_id)
    if source is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Audit source not found"))
    return source


@router.get("/sources")
async def list_sources(db: DbSession, _: AdminUser) -> SourcesOut:
    clusters = {c.id: c for c in await db.scalars(select(Cluster))}
    sources = list(await db.scalars(select(AuditSource).order_by(AuditSource.id)))
    out = [_out(s, clusters) for s in sources]
    covered = {c.id for s in out for c in s.clusters} | {s.cluster_id for s in sources if s.enabled}
    return SourcesOut(
        telemetry=bool(await load_setting(db, TELEMETRY_SETTING)),
        sources=out,
        uncovered=[
            SeenCluster(id=c.id, name=c.name, seen_at=None)
            for c in sorted(clusters.values(), key=lambda c: c.name)
            if c.id not in covered
        ],
    )


async def _check(db: DbSession, settings: AppSettings, body: SourceTest) -> dict[str, Any]:
    host = await _cluster(db, body.cluster_id)
    clusters = list(await db.scalars(select(Cluster)))
    try:
        async with ESClient(cluster_connection(host, _box(settings)), ca_bundle=settings.ca_bundle) as es:
            return await check(es, body.pattern, body.profile, clusters)
    except (ESError, ESUnavailable) as exc:
        return {"ok": False, "error": str(exc)[:500], "warnings": [], "clusters": [], "samples": []}


@router.post("/sources/test")
async def test_source(body: SourceTest, db: DbSession, _: AdminUser, settings: AppSettings) -> dict[str, Any]:
    """Can the portal read this stream, which shape are its events, and which clusters are they from?"""
    return await _check(db, settings, body)


@router.post("/sources", status_code=status.HTTP_201_CREATED)
async def create_source(
    body: SourceIn, request: Request, db: DbSession, admin: AdminUser, settings: AppSettings
) -> SourceOut:
    result = await _check(db, settings, body)
    if not result["ok"]:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, result.get("error") or t("The audit stream cannot be read")
        )
    now = datetime.now(UTC)
    start = int((now - timedelta(days=body.history_days)).timestamp() * 1000) - SETTLE_MS
    remembered = (await load_setting(db, READ_UNTIL) or {}).get(f"{body.cluster_id}|{body.pattern}")
    if remembered:
        start = max(start, int(remembered))
    source = AuditSource(
        cluster_id=body.cluster_id,
        pattern=body.pattern,
        profile=body.profile,
        detected_profile=result.get("detected_profile"),
        cursor_ms=start,
        started_ms=start,
        status="waiting",
        stats={},
        created_by=admin.username,
    )
    db.add(source)
    await db.flush()
    record(
        db,
        "audit_source.create",
        user=admin,
        target_type="audit_source",
        target_id=source.id,
        details={"cluster_id": body.cluster_id, "pattern": body.pattern, "history_days": body.history_days},
        ip=client_ip(request),
    )
    await db.commit()
    clusters = {c.id: c for c in await db.scalars(select(Cluster))}
    return _out(source, clusters)


@router.put("/sources/{source_id}")
async def update_source(
    source_id: int, body: SourceUpdate, request: Request, db: DbSession, admin: AdminUser
) -> SourceOut:
    source = await _source(db, source_id)
    changes = body.model_dump(exclude_none=True)
    if body.enabled is not None:
        source.enabled = body.enabled
        if body.enabled and source.status == "error":
            source.status, source.status_message = "waiting", None
    if body.profile is not None and body.profile != source.profile:
        source.profile = body.profile
        source.detected_profile = None
    record(
        db,
        "audit_source.update",
        user=admin,
        target_type="audit_source",
        target_id=source.id,
        details=changes,
        ip=client_ip(request),
    )
    await db.commit()
    clusters = {c.id: c for c in await db.scalars(select(Cluster))}
    return _out(source, clusters)


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_source(source_id: int, request: Request, db: DbSession, admin: AdminUser) -> Response:
    """Stop reading a stream. What was read stays; adding the stream again continues where it stopped."""
    source = await _source(db, source_id)
    read_until = await load_setting(db, READ_UNTIL) or {}
    key = f"{source.cluster_id}|{source.pattern}"
    read_until[key] = max(int(read_until.get(key, 0)), source.cursor_ms)
    await save_setting(db, READ_UNTIL, read_until, by=admin.username)
    record(
        db,
        "audit_source.delete",
        user=admin,
        target_type="audit_source",
        target_id=source.id,
        details={"cluster_id": source.cluster_id, "pattern": source.pattern},
        ip=client_ip(request),
    )
    await db.delete(source)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
