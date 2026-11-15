"""The data catalog (families and indices across every cluster), field search, and the activity timeline."""

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import and_, func, select

from esm.api.deps import DbSession, ViewerUser
from esm.api.routers.fleet import IndexOut, RangeName, object_summary
from esm.db.models import ChangeEvent, Cluster, Environment, EsFamily, EsIndex, EsObject, MappingField
from esm.telemetry.reader import FAMILY_SERIES

router = APIRouter(prefix="/api", tags=["catalog"])


class FamilyOut(BaseModel):
    id: int
    cluster_id: int
    cluster: str
    environment: str
    key: str
    name: str
    kind: str
    pattern: str
    template: str | None
    index_count: int
    docs_count: int
    store_bytes: int
    pri_store_bytes: int
    shards: int
    index_mode: str | None
    content: str | None
    ds_type: str | None
    newest_index: str | None
    oldest_created_at: datetime | None
    newest_created_at: datetime | None
    lifecycle_policy: str | None
    lifecycle_errors: int
    mapping_variants: int
    max_field_count: int | None
    conflicts: int
    indexing_rate: float | None
    search_rate: float | None


def family_out(fam: EsFamily, cluster: Cluster) -> FamilyOut:
    return FamilyOut(
        id=fam.id,
        cluster_id=cluster.id,
        cluster=cluster.name,
        environment=cluster.environment.slug,
        key=fam.key,
        name=fam.name,
        kind=fam.kind,
        pattern=fam.pattern,
        template=fam.template,
        index_count=fam.index_count,
        docs_count=fam.docs_count,
        store_bytes=fam.store_bytes,
        pri_store_bytes=fam.pri_store_bytes,
        shards=fam.shards,
        index_mode=fam.index_mode,
        content=fam.content,
        ds_type=fam.ds_type,
        newest_index=fam.newest_index,
        oldest_created_at=fam.oldest_created_at,
        newest_created_at=fam.newest_created_at,
        lifecycle_policy=fam.lifecycle_policy,
        lifecycle_errors=fam.lifecycle_errors,
        mapping_variants=fam.mapping_variants,
        max_field_count=fam.max_field_count,
        conflicts=len(fam.type_conflicts or {}),
        indexing_rate=fam.indexing_rate,
        search_rate=fam.search_rate,
    )


@router.get("/catalog/families")
async def families(
    db: DbSession,
    _: ViewerUser,
    environment: str | None = None,
    cluster_id: int | None = None,
    kind: str | None = None,
    index_mode: str | None = None,
    content: str | None = None,
    q: str | None = None,
    include_hidden: bool = False,
) -> list[FamilyOut]:
    query = (
        select(EsFamily, Cluster)
        .join(Cluster, Cluster.id == EsFamily.cluster_id)
        .join(Environment, Environment.id == Cluster.environment_id)
        .where(EsFamily.deleted_at.is_(None))
    )
    if not include_hidden:
        query = query.where(EsFamily.hidden.is_(False))
    for column, value in (
        (Environment.slug, environment),
        (Cluster.id, cluster_id),
        (EsFamily.kind, kind),
        (EsFamily.index_mode, index_mode),
        (EsFamily.content, content),
    ):
        if value is not None:
            query = query.where(column == value)
    if q:
        query = query.where(EsFamily.name.ilike(f"%{q}%"))
    rows = await db.execute(query.order_by(EsFamily.store_bytes.desc()).limit(5000))
    return [family_out(fam, cluster) for fam, cluster in rows]


class FamilyDetail(FamilyOut):
    indices: list[IndexOut]
    type_conflicts: dict[str, Any]
    template_summary: dict[str, Any] | None
    fields: list[dict[str, Any]]


@router.get("/catalog/families/{family_id}")
async def family_detail(family_id: int, db: DbSession, _: ViewerUser) -> FamilyDetail:
    fam = await db.get(EsFamily, family_id)
    if fam is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Family not found")
    cluster = await db.get(Cluster, fam.cluster_id)
    assert cluster is not None
    members = list(
        await db.scalars(
            select(EsIndex)
            .where(
                EsIndex.cluster_id == fam.cluster_id,
                EsIndex.family_key == fam.key,
                EsIndex.deleted_at.is_(None),
            )
            .order_by(EsIndex.created_at_es.desc().nulls_last())
        )
    )
    template_summary = None
    if fam.template:
        template = await db.get(EsObject, (fam.cluster_id, "index_template", fam.template)) or await db.get(
            EsObject, (fam.cluster_id, "legacy_template", fam.template)
        )
        if template:
            template_summary = {
                "name": template.name,
                "kind": template.kind,
                **object_summary(template.kind, template.body),
            }
    newest = next((m for m in members if m.mapping_hash), None)
    fields: list[dict[str, Any]] = []
    if newest:
        rows = await db.execute(
            select(MappingField.path, MappingField.type, MappingField.params)
            .where(MappingField.hash == newest.mapping_hash)
            .order_by(MappingField.path)
        )
        fields = [{"path": p, "type": t, "params": params} for p, t, params in rows]
    return FamilyDetail(
        **family_out(fam, cluster).model_dump(),
        indices=[IndexOut.model_validate(m) for m in members],
        type_conflicts=fam.type_conflicts or {},
        template_summary=template_summary,
        fields=fields,
    )


@router.get("/catalog/families/{family_id}/metrics")
async def family_metrics(
    family_id: int, request: Request, db: DbSession, _: ViewerUser, range: RangeName = "7d"
) -> dict[str, Any]:
    fam = await db.get(EsFamily, family_id)
    if fam is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Family not found")
    result: dict[str, Any] = await request.app.state.telemetry.series(
        db, "family-metrics", {"cluster.id": str(fam.cluster_id), "family.key": fam.key}, FAMILY_SERIES, range
    )
    return result


class FieldHit(BaseModel):
    path: str
    type: str
    cluster_id: int
    cluster: str
    environment: str
    family_id: int | None
    family: str | None
    indices: int


@router.get("/catalog/fields")
async def field_search(
    db: DbSession, _: ViewerUser, name: str = Query(min_length=2, max_length=200), exact: bool = False
) -> list[FieldHit]:
    """Which index families have a field with this name (or containing it), and with which type."""
    condition = MappingField.path == name if exact else MappingField.path.ilike(f"%{name}%")
    query = (
        select(
            MappingField.path,
            MappingField.type,
            Cluster.id,
            Cluster.name,
            Environment.slug,
            EsFamily.id,
            EsFamily.name,
            func.count(EsIndex.uuid),
        )
        .join(EsIndex, EsIndex.mapping_hash == MappingField.hash)
        .join(Cluster, Cluster.id == EsIndex.cluster_id)
        .join(Environment, Environment.id == Cluster.environment_id)
        .outerjoin(
            EsFamily, and_(EsFamily.cluster_id == EsIndex.cluster_id, EsFamily.key == EsIndex.family_key)
        )
        .where(
            condition, EsIndex.deleted_at.is_(None), EsIndex.system.is_(False), ~EsIndex.name.startswith(".")
        )
        .group_by(
            MappingField.path,
            MappingField.type,
            Cluster.id,
            Cluster.name,
            Environment.slug,
            EsFamily.id,
            EsFamily.name,
        )
        .order_by(MappingField.path, Cluster.name)
        .limit(500)
    )
    return [
        FieldHit(
            path=p,
            type=t,
            cluster_id=cid,
            cluster=cname,
            environment=env,
            family_id=fid,
            family=fname,
            indices=count,
        )
        for p, t, cid, cname, env, fid, fname, count in await db.execute(query)
    ]


class EventOut(BaseModel):
    id: int
    ts: datetime
    cluster_id: int
    cluster: str
    environment: str
    kind: str
    object_kind: str
    object_name: str
    family_key: str | None
    severity: str
    summary: str
    details: dict[str, Any]
    actor: dict[str, Any] | None


class EventPage(BaseModel):
    events: list[EventOut]
    next_before: int | None


@router.get("/activity")
async def activity(
    db: DbSession,
    _: ViewerUser,
    cluster_id: int | None = None,
    environment: str | None = None,
    kind: str | None = None,
    severity: Literal["info", "warning", "critical"] | None = None,
    q: str | None = None,
    before: int | None = None,
    limit: int = Query(default=100, le=500),
) -> EventPage:
    query = (
        select(ChangeEvent, Cluster.name, Environment.slug)
        .join(Cluster, Cluster.id == ChangeEvent.cluster_id)
        .join(Environment, Environment.id == Cluster.environment_id)
    )
    if cluster_id is not None:
        query = query.where(ChangeEvent.cluster_id == cluster_id)
    if environment:
        query = query.where(Environment.slug == environment)
    if kind:
        query = query.where(ChangeEvent.kind.startswith(kind))
    if severity:
        query = query.where(ChangeEvent.severity == severity)
    if q:
        query = query.where(ChangeEvent.summary.ilike(f"%{q}%"))
    if before:
        query = query.where(ChangeEvent.id < before)
    rows = list(await db.execute(query.order_by(ChangeEvent.id.desc()).limit(limit + 1)))
    events = [
        EventOut(
            id=e.id,
            ts=e.ts,
            cluster_id=e.cluster_id,
            cluster=cname,
            environment=env,
            kind=e.kind,
            object_kind=e.object_kind,
            object_name=e.object_name,
            family_key=e.family_key,
            severity=e.severity,
            summary=e.summary,
            details=e.details,
            actor=e.actor,
        )
        for e, cname, env in rows[:limit]
    ]
    return EventPage(events=events, next_before=events[-1].id if len(rows) > limit else None)
