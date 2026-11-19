"""The data catalog (families and indices across every cluster): fields and where they came from, template
drift, mapping history, field usage, disk usage per field; plus field search and the activity timeline."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

import pydantic
from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from esm import disk_usage, i18n, ownership, samples
from esm.api.access import can_view_mapping, ensure_family_visible
from esm.api.deps import AdminUser, AnyUser, AppSettings, DbSession, ViewerUser, client_ip
from esm.api.routers.fleet import IndexOut, RangeName, object_summary
from esm.audit.correlate import actor_out
from esm.catalog import mappings, templates
from esm.catalog.classify import time_field
from esm.catalog.mappings import Field
from esm.clusters import connection, credentials_payload, secret_box
from esm.config import Settings
from esm.crypto import MasterKeyMissing
from esm.db.models import (
    ChangeEvent,
    Cluster,
    DiskUsageReport,
    Environment,
    EsFamily,
    EsIndex,
    EsObject,
    FamilyMappingVersion,
    MappingBlob,
    MappingField,
    Project,
)
from esm.es import api
from esm.es.client import ESClient, ESError, ESUnavailable
from esm.i18n import t
from esm.portal_audit import record
from esm.telemetry.reader import FAMILY_SERIES

router = APIRouter(prefix="/api", tags=["catalog"])

NOT_USED = {"any": 0, "search": 0, "doc_values": 0, "stored": 0, "knn": 0}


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
    fields_limit: int | None
    conflicts: int
    drift: dict[str, Any] | None
    field_usage_since: datetime | None
    indexing_rate: float | None
    search_rate: float | None
    project_id: int | None
    project: str | None  # the owning project's slug
    owner_source: str | None  # assigned | meta | rule
    owner_detail: str | None
    meta_project: str | None  # the project its _meta names, whether or not it exists
    meta_source: str | None  # where: index mapping, data stream or index template


async def project_slugs(db: AsyncSession) -> dict[int, str]:
    return {pid: slug for pid, slug in await db.execute(select(Project.id, Project.slug))}


def family_out(fam: EsFamily, cluster: Cluster, slugs: dict[int, str]) -> FamilyOut:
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
        fields_limit=fam.fields_limit,
        conflicts=len(fam.type_conflicts or {}),
        drift=fam.drift,
        field_usage_since=fam.field_usage_since,
        indexing_rate=fam.indexing_rate,
        search_rate=fam.search_rate,
        project_id=fam.project_id,
        project=slugs.get(fam.project_id) if fam.project_id else None,
        owner_source=fam.owner_source,
        owner_detail=ownership.detail_out(fam.owner_source, fam.owner_detail),
        meta_project=fam.meta_project,
        meta_source=fam.meta_source,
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
    project_id: int | None = None,
    unowned: bool = False,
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
        (EsFamily.project_id, project_id),
    ):
        if value is not None:
            query = query.where(column == value)
    if q:
        query = query.where(EsFamily.name.ilike(f"%{q}%"))
    if unowned:
        query = query.where(EsFamily.project_id.is_(None))
    rows = await db.execute(query.order_by(EsFamily.store_bytes.desc()).limit(5000))
    slugs = await project_slugs(db)
    return [family_out(fam, cluster, slugs) for fam, cluster in rows]


# ---------------------------------------------------------------- one family
async def _family_or_404(db: AsyncSession, family_id: int) -> tuple[EsFamily, Cluster]:
    fam = await db.get(EsFamily, family_id)
    if fam is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Index pattern not found"))
    cluster = await db.get(Cluster, fam.cluster_id)
    assert cluster is not None
    return fam, cluster


async def _members(db: AsyncSession, fam: EsFamily) -> list[EsIndex]:
    """Current indices of the family, newest first."""
    return list(
        await db.scalars(
            select(EsIndex)
            .where(
                EsIndex.cluster_id == fam.cluster_id,
                EsIndex.family_key == fam.key,
                EsIndex.deleted_at.is_(None),
            )
            .order_by(EsIndex.created_at_es.desc().nulls_last(), EsIndex.name.desc())
        )
    )


async def _fields(db: AsyncSession, digests: list[str]) -> dict[str, list[Field]]:
    out: dict[str, list[Field]] = {digest: [] for digest in digests}
    rows = await db.execute(
        select(MappingField.hash, MappingField.path, MappingField.type, MappingField.params)
        .where(MappingField.hash.in_(digests))
        .order_by(MappingField.path)
    )
    for digest, path, ftype, params in rows:
        out[digest].append(Field(path, ftype, params or {}))
    return out


@dataclass
class _Template:
    row: EsObject
    components: dict[str, EsObject]
    resolved: templates.TemplateMapping


async def _template(db: AsyncSession, fam: EsFamily) -> _Template | None:
    """The family's governing template, with its component templates and effective mapping."""
    if not fam.template:
        return None
    row: EsObject | None = None
    for kind in ("index_template", "legacy_template"):
        found = await db.get(EsObject, (fam.cluster_id, kind, fam.template))
        if found is not None and found.deleted_at is None:
            row = found
            break
    if row is None:
        return None
    names = list(row.body.get("composed_of") or []) if row.kind == "index_template" else []
    components: dict[str, EsObject] = {}
    if names:
        rows = await db.scalars(
            select(EsObject).where(
                EsObject.cluster_id == fam.cluster_id,
                EsObject.kind == "component_template",
                EsObject.name.in_(names),
                EsObject.deleted_at.is_(None),
            )
        )
        components = {c.name: c for c in rows}
    resolved = templates.resolve(row.name, row.kind, row.body, {n: c.body for n, c in components.items()})
    return _Template(row, components, resolved)


def _compare(newest: EsIndex, present: list[Field], template: _Template) -> templates.Comparison:
    implicit = templates.implicit_fields(newest.index_mode, newest.data_stream is not None)
    return templates.compare(present, template.resolved.mapping, implicit)


class FieldOut(BaseModel):
    path: str
    type: str
    params: dict[str, Any]
    # template | dynamic | elasticsearch | dynamic_template:<name>; null when the pattern has no template
    origin: str | None
    usage: dict[str, int] | None  # null until field usage was collected; zeros = not used since then
    conflict: bool


class FamilyDetail(FamilyOut):
    indices: list[IndexOut]
    type_conflicts: dict[str, Any]
    template_summary: dict[str, Any] | None
    newest_mapping: str | None  # mapping hash of the newest index: the fields below
    fields: list[FieldOut]
    field_usage_at: datetime | None
    versions: int
    disk_usage: dict[str, Any] | None  # may this cluster's account analyze disk usage
    samples: dict[str, Any]  # sample viewer: enabled on this portal, and the account saved for the cluster


def _saved_sample_account(cluster: Cluster, settings: Settings) -> str | None:
    if not cluster.sample_credentials_enc:
        return None
    try:
        return _account(secret_box(settings).decrypt(cluster.sample_credentials_enc))
    except MasterKeyMissing:
        return t("saved account")


def _account(credentials: dict[str, Any]) -> str:
    return str(credentials.get("username") or t("API key"))


@router.get("/catalog/families/{family_id}")
async def family_detail(family_id: int, db: DbSession, user: AnyUser, settings: AppSettings) -> FamilyDetail:
    fam, cluster = await _family_or_404(db, family_id)
    await ensure_family_visible(db, user, fam)
    members = await _members(db, fam)
    template = await _template(db, fam)
    newest = next((m for m in members if m.mapping_hash), None)
    fields: list[FieldOut] = []
    if newest and newest.mapping_hash:
        present = (await _fields(db, [newest.mapping_hash]))[newest.mapping_hash]
        origins = _compare(newest, present, template).origins if template else {}
        usage, conflicts = fam.field_usage, fam.type_conflicts or {}
        fields = [
            FieldOut(
                path=f.path,
                type=f.type,
                params=f.params,
                origin=origins.get(f.path),
                usage=None if usage is None else usage.get(f.path, NOT_USED),
                conflict=f.path in conflicts,
            )
            for f in present
        ]
    versions = await db.scalar(
        select(func.count())
        .select_from(FamilyMappingVersion)
        .where(FamilyMappingVersion.cluster_id == fam.cluster_id, FamilyMappingVersion.family_key == fam.key)
    )
    return FamilyDetail(
        **family_out(fam, cluster, await project_slugs(db)).model_dump(),
        indices=[IndexOut.model_validate(m) for m in members],
        type_conflicts=fam.type_conflicts or {},
        template_summary=(
            {
                "name": template.row.name,
                "kind": template.row.kind,
                **object_summary(template.row.kind, template.row.body),
            }
            if template
            else None
        ),
        newest_mapping=newest.mapping_hash if newest else None,
        fields=fields,
        field_usage_at=fam.field_usage_at,
        versions=versions or 0,
        disk_usage=(cluster.capabilities or {}).get("disk_usage"),
        samples={
            "enabled": settings.sample_viewer,
            "saved_account": _saved_sample_account(cluster, settings),
        },
    )


@router.get("/catalog/families/{family_id}/metrics")
async def family_metrics(
    family_id: int, request: Request, db: DbSession, user: AnyUser, range: RangeName = "7d"
) -> dict[str, Any]:
    fam, _cluster = await _family_or_404(db, family_id)
    await ensure_family_visible(db, user, fam)
    result: dict[str, Any] = await request.app.state.telemetry.series(
        db, "family-metrics", {"cluster.id": str(fam.cluster_id), "family.key": fam.key}, FAMILY_SERIES, range
    )
    return result


# ---------------------------------------------------------------- template and drift
class TemplateComponent(BaseModel):
    name: str
    exists: bool
    fields: int
    builtin: bool
    managed_by_esm: bool


class DynamicTemplateOut(BaseModel):
    name: str
    definition: dict[str, Any]
    fields: list[str]  # fields of the newest index this dynamic template created


class TemplateDetail(BaseModel):
    template: dict[str, Any] | None  # null: no template governs this pattern
    index: str | None  # the index compared with the template (the newest)
    components: list[TemplateComponent]
    fields: list[dict[str, Any]]  # what the template defines (components merged in order)
    dynamic: Any  # the template's "dynamic" setting: true (default), false, strict or runtime
    dynamic_templates: list[DynamicTemplateOut]
    from_template: list[str]
    dynamic_fields: list[dict[str, str]]  # added by plain dynamic mapping
    elasticsearch_fields: list[str]  # added by Elasticsearch itself (data streams, logsdb)
    differs: list[dict[str, Any]]
    missing: list[dict[str, str]]
    summary: dict[str, int]


@router.get("/catalog/families/{family_id}/template")
async def family_template(family_id: int, db: DbSession, user: AnyUser) -> TemplateDetail:
    fam, _cluster = await _family_or_404(db, family_id)
    await ensure_family_visible(db, user, fam)
    template = await _template(db, fam)
    if template is None:
        return TemplateDetail(
            template=None,
            index=None,
            components=[],
            fields=[],
            dynamic=None,
            dynamic_templates=[],
            from_template=[],
            dynamic_fields=[],
            elasticsearch_fields=[],
            differs=[],
            missing=[],
            summary={},
        )
    body, effective = template.row.body, template.resolved.mapping
    components = []
    for name in body.get("composed_of") or []:
        component = template.components.get(name)
        own = templates.unwrap(((component.body if component else {}).get("template") or {}).get("mappings"))
        components.append(
            TemplateComponent(
                name=name,
                exists=component is not None,
                fields=len(mappings.flatten(own)),
                builtin=bool(component and component.builtin),
                managed_by_esm=bool(component and component.managed_by_esm),
            )
        )
    members = await _members(db, fam)
    newest = next((m for m in members if m.mapping_hash), None)
    comparison = None
    present: list[Field] = []
    if newest and newest.mapping_hash:
        present = (await _fields(db, [newest.mapping_hash]))[newest.mapping_hash]
        comparison = _compare(newest, present, template)
    types = {f.path: f.type for f in present}
    by_rule: dict[str, list[str]] = {}
    for path, origin in (comparison.origins if comparison else {}).items():
        if origin.startswith(templates.DYNAMIC_TEMPLATE):
            by_rule.setdefault(origin.removeprefix(templates.DYNAMIC_TEMPLATE), []).append(path)
    return TemplateDetail(
        template={
            "name": template.row.name,
            "kind": template.row.kind,
            "index_patterns": body.get("index_patterns") or [],
            "priority": body.get("priority", body.get("order")),
            "version": body.get("version"),
            "data_stream": "data_stream" in body,
            "meta": body.get("_meta"),
            "builtin": template.row.builtin,
            "managed_by_esm": template.row.managed_by_esm,
            "missing_components": template.resolved.missing_components,
        },
        index=newest.name if newest else None,
        components=components,
        fields=[{"path": f.path, "type": f.type, "params": f.params} for f in mappings.flatten(effective)],
        dynamic=effective.get("dynamic"),
        dynamic_templates=[
            DynamicTemplateOut(name=name, definition=spec, fields=by_rule.get(name, []))
            for entry in effective.get("dynamic_templates") or []
            for name, spec in entry.items()
        ],
        from_template=comparison.fields_by_origin(templates.TEMPLATE) if comparison else [],
        dynamic_fields=(
            [{"path": p, "type": types[p]} for p in comparison.fields_by_origin(templates.DYNAMIC)]
            if comparison
            else []
        ),
        elasticsearch_fields=comparison.fields_by_origin(templates.ELASTICSEARCH) if comparison else [],
        differs=comparison.differs if comparison else [],
        missing=[{"path": f.path, "type": f.type} for f in comparison.missing] if comparison else [],
        summary=comparison.summary() if comparison else {},
    )


# ---------------------------------------------------------------- mapping history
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


def _event_out(e: ChangeEvent, cluster: str, environment: str) -> EventOut:
    return EventOut(
        id=e.id,
        ts=e.ts,
        cluster_id=e.cluster_id,
        cluster=cluster,
        environment=environment,
        kind=e.kind,
        object_kind=e.object_kind,
        object_name=e.object_name,
        family_key=e.family_key,
        severity=e.severity,
        summary=i18n.render(e.summary_msg, fallback=e.summary) or e.summary,
        details=e.details,
        actor=actor_out(e.actor),
    )


class VersionOut(BaseModel):
    number: int
    hash: str
    first_seen_at: datetime
    last_seen_at: datetime
    first_index: str
    first_index_created_at: datetime | None
    field_count: int | None
    indices: int  # current indices with this mapping
    change: dict[str, Any] | None  # field by field, from the previous version
    summary: str | None


class FamilyHistory(BaseModel):
    versions: list[VersionOut]
    events: list[EventOut]  # changes to the family's indices, its template and component templates


@router.get("/catalog/families/{family_id}/history")
async def family_history(family_id: int, db: DbSession, user: AnyUser) -> FamilyHistory:
    fam, cluster = await _family_or_404(db, family_id)
    await ensure_family_visible(db, user, fam)
    rows = list(
        await db.scalars(
            select(FamilyMappingVersion)
            .where(
                FamilyMappingVersion.cluster_id == fam.cluster_id, FamilyMappingVersion.family_key == fam.key
            )
            # The first run sees every version at once: then the indices' creation order decides.
            .order_by(
                FamilyMappingVersion.first_seen_at,
                FamilyMappingVersion.first_index_created_at.nulls_last(),
                FamilyMappingVersion.first_index,
            )
        )
    )
    digests = [r.hash for r in rows]
    fields = await _fields(db, digests)
    in_use = await db.execute(
        select(EsIndex.mapping_hash, func.count())
        .where(
            EsIndex.cluster_id == fam.cluster_id,
            EsIndex.family_key == fam.key,
            EsIndex.deleted_at.is_(None),
            EsIndex.mapping_hash.in_(digests),
        )
        .group_by(EsIndex.mapping_hash)
    )
    counts: dict[str | None, int] = {digest: n for digest, n in in_use}
    sizes = await db.execute(
        select(MappingBlob.hash, MappingBlob.field_count).where(MappingBlob.hash.in_(digests))
    )
    field_counts: dict[str, int] = {digest: n for digest, n in sizes}
    versions: list[VersionOut] = []
    previous: str | None = None
    for number, row in enumerate(rows, start=1):
        change = mappings.diff_fields(fields[previous], fields[row.hash]) if previous else None
        versions.append(
            VersionOut(
                number=number,
                hash=row.hash,
                first_seen_at=row.first_seen_at,
                last_seen_at=row.last_seen_at,
                first_index=row.first_index,
                first_index_created_at=row.first_index_created_at,
                field_count=field_counts.get(row.hash),
                indices=counts.get(row.hash, 0),
                change=change.as_dict() if change else None,
                summary=change.summary() if change else None,
            )
        )
        previous = row.hash

    related = [ChangeEvent.family_key == fam.key]
    if fam.template:
        related.append(
            and_(
                ChangeEvent.object_kind.in_(("index_template", "legacy_template")),
                ChangeEvent.object_name == fam.template,
            )
        )
        template = await _template(db, fam)
        if template and template.resolved.components:
            related.append(
                and_(
                    ChangeEvent.object_kind == "component_template",
                    ChangeEvent.object_name.in_(template.resolved.components),
                )
            )
    events = await db.scalars(
        select(ChangeEvent)
        .where(ChangeEvent.cluster_id == fam.cluster_id, or_(*related))
        .order_by(ChangeEvent.id.desc())
        .limit(200)
    )
    env = cluster.environment.slug
    return FamilyHistory(versions=versions, events=[_event_out(e, cluster.name, env) for e in events])


class MappingOut(BaseModel):
    hash: str
    field_count: int
    body: dict[str, Any]


@router.get("/catalog/mappings/{digest}")
async def mapping_body(digest: str, db: DbSession, user: AnyUser) -> MappingOut:
    blob = await db.get(MappingBlob, digest) if await can_view_mapping(db, user, digest) else None
    if blob is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Mapping not found"))
    return MappingOut(hash=blob.hash, field_count=blob.field_count, body=blob.body)


class MappingChange(BaseModel):
    summary: str
    change: dict[str, Any]


@router.get("/catalog/mapping-diff")
async def mapping_diff(
    db: DbSession,
    user: AnyUser,
    old: str = Query(min_length=64, max_length=64),
    new: str = Query(min_length=64, max_length=64),
) -> MappingChange:
    """Field by field, what changed between two stored mappings."""
    found = await _fields(db, [old, new])
    visible = await can_view_mapping(db, user, old) and await can_view_mapping(db, user, new)
    if not visible or not await db.get(MappingBlob, old) or not await db.get(MappingBlob, new):
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Mapping not found"))
    change = mappings.diff_fields(found[old], found[new])
    return MappingChange(summary=change.summary(), change=change.as_dict())


# ---------------------------------------------------------------- disk usage per field (on demand)
class DiskUsageIn(BaseModel):
    index: str | None = None  # default: the newest open index of the pattern


class DiskUsageOut(BaseModel):
    id: int
    index_name: str
    status: str  # running | done | failed
    requested_by: str | None
    requested_at: datetime
    finished_at: datetime | None
    result: dict[str, Any] | None
    error: str | None


def _report_out(report: DiskUsageReport) -> DiskUsageOut:
    state, error = disk_usage.status_of(report)
    return DiskUsageOut(
        id=report.id,
        index_name=report.index_name,
        status=state,
        requested_by=report.requested_by,
        requested_at=report.requested_at,
        finished_at=report.finished_at,
        result=report.result,
        error=error,
    )


@router.get("/catalog/families/{family_id}/disk-usage")
async def disk_usage_reports(family_id: int, db: DbSession, user: AnyUser) -> list[DiskUsageOut]:
    fam, _cluster = await _family_or_404(db, family_id)
    await ensure_family_visible(db, user, fam)
    rows = await db.scalars(
        select(DiskUsageReport)
        .where(DiskUsageReport.cluster_id == fam.cluster_id, DiskUsageReport.family_key == fam.key)
        .order_by(DiskUsageReport.id.desc())
        .limit(10)
    )
    return [_report_out(r) for r in rows]


@router.post("/catalog/families/{family_id}/disk-usage", status_code=status.HTTP_202_ACCEPTED)
async def start_disk_usage(
    family_id: int,
    body: DiskUsageIn,
    request: Request,
    db: DbSession,
    admin: AdminUser,
    settings: AppSettings,
) -> DiskUsageOut:
    """Analyze how much disk each field of one index takes. Elasticsearch reads the whole index for this,
    so it runs in the background, one analysis per cluster at a time."""
    fam, cluster = await _family_or_404(db, family_id)
    capability = (cluster.capabilities or {}).get("disk_usage")
    if capability is not None and not capability.get("ok"):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            t(
                "The account ES Manager uses on this cluster may not analyze disk usage. Give it the role "
                "esm_disk_usage too (es-setup/README.md in the bundle)."
            ),
        )
    open_members = [m for m in await _members(db, fam) if m.status == "open"]
    if body.index:
        target = next((m for m in open_members if m.name == body.index), None)
    else:
        target = open_members[0] if open_members else None
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("No open index of this pattern has that name"))
    busy = await db.scalar(
        select(DiskUsageReport.id).where(
            DiskUsageReport.cluster_id == cluster.id,
            DiskUsageReport.status == "running",
            DiskUsageReport.requested_at > datetime.now(UTC) - disk_usage.STALE_AFTER,
        )
    )
    if busy:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            t("An analysis is already running on this cluster. Try again when it ends."),
        )
    report = DiskUsageReport(
        cluster_id=cluster.id,
        family_key=fam.key,
        index_name=target.name,
        status="running",
        requested_by=admin.username,
    )
    db.add(report)
    await db.flush()
    record(
        db,
        "catalog.disk_usage",
        user=admin,
        target_type="index",
        target_id=f"{cluster.slug}/{target.name}",
        details={"pattern": fam.name, "store_bytes": target.store_bytes},
        ip=client_ip(request),
    )
    await db.commit()
    await db.refresh(report)
    task = asyncio.create_task(disk_usage.run(request.app.state.sessionmaker, settings, report.id))
    request.app.state.background.add(task)
    task.add_done_callback(request.app.state.background.discard)
    return _report_out(report)


# ---------------------------------------------------------------- sample documents (admins, when enabled)
class SampleAccount(BaseModel):
    auth_type: Literal["basic", "api_key"] = "basic"
    username: str | None = pydantic.Field(default=None, max_length=256)
    password: str | None = pydantic.Field(default=None, max_length=1024)
    api_key: str | None = pydantic.Field(default=None, max_length=4096)


class SamplesIn(BaseModel):
    index: str | None = None  # default: the newest open index of the pattern
    size: int = pydantic.Field(default=5, ge=1, le=samples.MAX_DOCUMENTS)
    order: Literal["newest", "random"] = "newest"
    query: str | None = pydantic.Field(default=None, max_length=1000)  # Lucene query string syntax
    # An account that may read the index, for this request only; without it the saved account is used.
    account: SampleAccount | None = None
    remember: bool = False  # save the account above (encrypted) for this cluster


class SampleDocument(BaseModel):
    index: str
    id: str
    source: dict[str, Any] | None


class SamplesOut(BaseModel):
    index: str
    account: str
    documents: list[SampleDocument]
    hidden_values: int  # values of sensitive-looking fields that were hidden
    sorted_by: str | None  # the time field newest-first used; null: random, or the index has no time field
    saved_account: str | None


@router.post("/catalog/families/{family_id}/samples")
async def sample_documents(
    family_id: int,
    body: SamplesIn,
    request: Request,
    db: DbSession,
    admin: AdminUser,
    settings: AppSettings,
) -> SamplesOut:
    """A few documents of one index, read live with an account that may read it. Nothing is stored;
    every view is recorded in the portal audit log."""
    if not settings.sample_viewer:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            t("The sample document viewer is off for this portal (Helm value config.sampleViewer)."),
        )
    fam, cluster = await _family_or_404(db, family_id)
    try:
        box = secret_box(settings)
        if body.account:
            credentials = credentials_payload(
                body.account.auth_type, body.account.username, body.account.password, body.account.api_key
            )
            if not (credentials.get("password") or credentials.get("api_key")):
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_CONTENT, t("Enter the password or the API key")
                )
        elif cluster.sample_credentials_enc:
            credentials = box.decrypt(cluster.sample_credentials_enc)
        else:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                t("Enter an Elasticsearch account that may read this index, or save one for this cluster."),
            )
    except MasterKeyMissing as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    members = [m for m in await _members(db, fam) if m.status == "open"]
    target = (
        next((m for m in members if m.name == body.index), None) if body.index else next(iter(members), None)
    )
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("No open index of this pattern has that name"))
    fields = (await _fields(db, [target.mapping_hash]))[target.mapping_hash] if target.mapping_hash else []
    newest_by = time_field(fields) if body.order == "newest" else None
    search = samples.search_body(body.size, body.order, body.query, newest_by)
    conn = connection(cluster.hosts, cluster.tls_mode, cluster.ca_pem, credentials)
    try:
        async with ESClient(conn, ca_bundle=settings.ca_bundle) as es:
            found = await api.search_samples(es, target.name, search)
    except ESError as exc:
        if exc.status == 401:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, t("Elasticsearch rejected this account.")
            ) from exc
        if exc.status == 403:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                t("This account may not read {name} (it needs the read privilege).", name=target.name),
            ) from exc
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"{exc.error_type}: {exc.reason}",
        ) from exc
    except ESUnavailable as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, t("The cluster did not answer: {exc}", exc=exc)
        ) from exc

    names = samples.sensitive_names(settings.sample_redact)
    documents: list[SampleDocument] = []
    hidden = 0
    for hit in (found.get("hits") or {}).get("hits") or []:
        source, count = (
            samples.redact(hit.get("_source"), names) if hit.get("_source") is not None else (None, 0)
        )
        hidden += count
        documents.append(SampleDocument(index=str(hit.get("_index")), id=str(hit.get("_id")), source=source))
    ip = client_ip(request)
    if body.account and body.remember:  # only an account that just worked is saved
        cluster.sample_credentials_enc = box.encrypt(credentials)
        record(
            db,
            "cluster.sample_account_saved",
            user=admin,
            target_type="cluster",
            target_id=cluster.id,
            details={"account": _account(credentials)},
            ip=ip,
        )
    record(
        db,
        "catalog.sample_view",
        user=admin,
        target_type="index",
        target_id=f"{cluster.slug}/{target.name}",
        details={
            "documents": len(documents),
            "order": body.order,
            "query": body.query,
            "account": _account(credentials),
            "account_kind": "entered" if body.account else "saved",
        },
        ip=ip,
    )
    await db.commit()
    return SamplesOut(
        index=target.name,
        account=_account(credentials),
        documents=documents,
        hidden_values=hidden,
        sorted_by=newest_by,
        saved_account=_saved_sample_account(cluster, settings),
    )


# ---------------------------------------------------------------- field search and activity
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
    who: str | None = Query(default=None, max_length=300),  # the user or API key name that made the change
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
    if who:
        query = query.where(ChangeEvent.actor["user"].astext == who)
    if before:
        query = query.where(ChangeEvent.id < before)
    rows = list(await db.execute(query.order_by(ChangeEvent.id.desc()).limit(limit + 1)))
    events = [_event_out(e, cname, env) for e, cname, env in rows[:limit]]
    return EventPage(events=events, next_before=events[-1].id if len(rows) > limit else None)
