"""A project's report: everything it has on Elasticsearch, end to end. For each cluster: its index patterns
with their indices and data streams (size, documents, age, lifecycle), the templates, lifecycle policies and
ingest pipelines behind them, and the roles, role mappings, users and API keys that reach its data; and its
requests. For a retired project, admins also get a script that deletes it all, to review and run themselves:
ES Manager never deletes data."""

import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from esm import ownership
from esm.api.access import can_view_project
from esm.api.deps import AdminUser, AnyUser, DbSession, client_ip
from esm.db.models import (
    Cluster,
    EsDataStream,
    EsFamily,
    EsIndex,
    EsObject,
    OnboardingRequest,
    Project,
    ProjectMember,
    User,
)
from esm.i18n import t
from esm.portal_audit import record

router = APIRouter(prefix="/api/projects", tags=["projects"])

OBJECT_KINDS = ("index_template", "component_template", "legacy_template", "ilm_policy", "ingest_pipeline")
ACCESS_KINDS = ("role", "role_mapping", "user", "api_key")


class ReportIndex(BaseModel):
    name: str
    data_stream: str | None
    health: str | None
    docs: int | None
    size: int | None
    primary_size: int | None
    created_at: datetime | None
    lifecycle_phase: str | None
    lifecycle_error: str | None


class ReportPattern(BaseModel):
    id: int
    name: str
    pattern: str
    kind: str
    index_mode: str | None
    indices: int
    docs: int
    size: int
    primary_size: int
    oldest: datetime | None
    newest: datetime | None
    template: str | None
    lifecycle_policy: str | None
    lifecycle_errors: int
    indexing_rate: float | None
    search_rate: float | None
    owned_because: str | None
    index_list: list[ReportIndex]


class ReportDataStream(BaseModel):
    name: str
    template: str | None
    lifecycle_policy: str | None
    backing_indices: int | None
    write_index: str | None
    size: int | None
    newest_document: datetime | None


class ReportObject(BaseModel):
    kind: str
    name: str
    why: str  # made by ES Manager for the project | used by its index patterns | reaches its data
    managed: bool  # made by ES Manager for this project: the delete script removes it
    detail: str | None


class ReportCluster(BaseModel):
    id: int
    name: str
    environment: str
    docs: int
    size: int
    indices: int
    patterns: list[ReportPattern]
    data_streams: list[ReportDataStream]
    objects: list[ReportObject]


class ReportRequest(BaseModel):
    id: int
    number: str
    kind: str
    status: str
    title: str
    created_at: datetime
    decided_at: datetime | None


class ProjectReport(BaseModel):
    id: int
    slug: str
    name: str
    team: str | None
    description: str | None
    criticality: str
    classification: str
    contacts: list[dict[str, Any]]
    directory_groups: list[str]
    members: int
    retired_at: datetime | None
    retired_by: str | None
    generated_at: datetime
    docs: int
    size: int
    indices: int
    indexing_rate: float
    search_rate: float
    newest_document: datetime | None
    clusters: list[ReportCluster]
    requests: list[ReportRequest]
    can_delete_script: bool  # an admin, and the project is retired


def _meta(row: EsObject) -> dict[str, Any]:
    body = row.body or {}
    if row.kind == "ilm_policy":
        body = body.get("policy", body) or {}
    if row.kind in ("role", "role_mapping", "api_key"):
        return body.get("metadata") or {}
    return body.get("_meta") or {}


def _mine(row: EsObject, slug: str) -> bool:
    meta = _meta(row)
    return meta.get("managed_by") == "esm" and meta.get("project") == slug


async def _project(db: AsyncSession, user: User, project_id: int) -> Project:
    project = await db.get(Project, project_id)
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Project not found"))
    if not await can_view_project(db, user, project_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, t("You are not a member of this project"))
    return project


async def build_report(db: AsyncSession, project: Project, admin: bool) -> ProjectReport:
    slug = project.slug
    families = list(
        await db.scalars(
            select(EsFamily)
            .where(EsFamily.project_id == project.id, EsFamily.deleted_at.is_(None))
            .order_by(EsFamily.store_bytes.desc())
        )
    )
    cluster_ids = {f.cluster_id for f in families}
    # Clusters where ES Manager set something up for the project, even with no data yet.
    plans = await db.execute(
        select(OnboardingRequest.target_cluster_id).where(
            OnboardingRequest.project_id == project.id, OnboardingRequest.target_cluster_id.is_not(None)
        )
    )
    cluster_ids |= {cid for (cid,) in plans if cid}
    clusters = {c.id: c for c in await db.scalars(select(Cluster).where(Cluster.id.in_(cluster_ids)))}
    pairs = [(f.cluster_id, f.key) for f in families]
    indices: dict[tuple[int, str], list[EsIndex]] = {}
    if pairs:
        for index in await db.scalars(
            select(EsIndex)
            .where(EsIndex.deleted_at.is_(None), tuple_(EsIndex.cluster_id, EsIndex.family_key).in_(pairs))
            .order_by(EsIndex.created_at_es.desc().nulls_last())
        ):
            indices.setdefault((index.cluster_id, index.family_key or ""), []).append(index)
    stream_names = {(i.cluster_id, i.data_stream) for rows in indices.values() for i in rows if i.data_stream}
    streams = {
        (s.cluster_id, s.name): s
        for s in await db.scalars(
            select(EsDataStream).where(
                EsDataStream.deleted_at.is_(None),
                tuple_(EsDataStream.cluster_id, EsDataStream.name).in_(stream_names or {(0, "")}),
            )
        )
    }
    objects = list(
        await db.scalars(
            select(EsObject).where(
                EsObject.cluster_id.in_(cluster_ids),
                EsObject.kind.in_(OBJECT_KINDS + ACCESS_KINDS),
                EsObject.deleted_at.is_(None),
            )
        )
    )
    names: dict[int, list[str]] = {}
    for fam in families:
        names.setdefault(fam.cluster_id, []).extend([fam.name, fam.pattern])
    for (cluster_id, _), rows in indices.items():
        names.setdefault(cluster_id, []).extend(i.name for i in rows)
    access = ownership.credentials(ownership.ProjectRef.of(project), names, objects)

    report_clusters: list[ReportCluster] = []
    for cluster_id, cluster in sorted(clusters.items(), key=lambda item: item[1].name):
        mine = [f for f in families if f.cluster_id == cluster_id]
        used_templates = {f.template for f in mine if f.template}
        used_policies = {f.lifecycle_policy for f in mine if f.lifecycle_policy}
        cluster_streams = [streams[k] for k in streams if k[0] == cluster_id]
        used_templates |= {s.template for s in cluster_streams if s.template}
        used_policies |= {s.ilm_policy for s in cluster_streams if s.ilm_policy}
        found: list[ReportObject] = []
        composed: set[str] = set()
        for row in objects:
            if row.cluster_id != cluster_id or row.kind not in OBJECT_KINDS:
                continue
            managed = _mine(row, slug)
            used = (row.kind in ("index_template", "legacy_template") and row.name in used_templates) or (
                row.kind == "ilm_policy" and row.name in used_policies
            )
            if managed or used:
                if row.kind == "index_template":
                    composed |= set((row.body or {}).get("composed_of") or [])
                found.append(
                    ReportObject(
                        kind=row.kind,
                        name=row.name,
                        why=t("made by ES Manager for the project")
                        if managed
                        else t("used by its index patterns"),
                        managed=managed,
                        detail=None,
                    )
                )
        listed = {(o.kind, o.name) for o in found}
        for row in objects:
            if (
                row.cluster_id == cluster_id
                and row.kind == "component_template"
                and row.name in composed
                and ("component_template", row.name) not in listed
            ):
                found.append(
                    ReportObject(
                        kind=row.kind,
                        name=row.name,
                        why=t("used by its index templates"),
                        managed=False,
                        detail=None,
                    )
                )
        for cred in access:
            if cred.cluster_id != cluster_id:
                continue
            known = next(
                (
                    o
                    for o in objects
                    if o.cluster_id == cluster_id and o.kind == cred.kind and o.name == cred.name
                ),
                None,
            )
            expires = (
                t("valid until {date}", date=f"{cred.expires_at:%Y-%m-%d}")
                if cred.expires_at
                else (t("never expires") if cred.never_expires else None)
            )
            found.append(
                ReportObject(
                    kind=cred.kind,
                    name=cred.name,
                    why=t("reaches its data ({access})", access=cred.access)
                    if cred.access
                    else t("belongs to it"),
                    managed=bool(known is not None and _mine(known, slug)),
                    detail=expires,
                )
            )
        listed = {(o.kind, o.name) for o in found}
        for row in objects:
            if (
                row.cluster_id == cluster_id
                and row.kind == "role_mapping"
                and _mine(row, slug)
                and ("role_mapping", row.name) not in listed
            ):
                groups = [
                    rule.get("field", {}).get("groups")
                    for rule in ((row.body or {}).get("rules") or {}).get("any") or []
                ]
                found.append(
                    ReportObject(
                        kind="role_mapping",
                        name=row.name,
                        why=t("made by ES Manager for the project"),
                        managed=True,
                        detail=", ".join(str(g) for g in groups if g) or None,
                    )
                )
        patterns = [
            ReportPattern(
                id=f.id,
                name=f.name,
                pattern=f.pattern,
                kind=f.kind,
                index_mode=f.index_mode,
                indices=f.index_count,
                docs=f.docs_count,
                size=f.store_bytes,
                primary_size=f.pri_store_bytes,
                oldest=f.oldest_created_at,
                newest=f.newest_created_at,
                template=f.template,
                lifecycle_policy=f.lifecycle_policy,
                lifecycle_errors=f.lifecycle_errors,
                indexing_rate=f.indexing_rate,
                search_rate=f.search_rate,
                owned_because=f.owner_detail or f.owner_source,
                index_list=[
                    ReportIndex(
                        name=i.name,
                        data_stream=i.data_stream,
                        health=i.health,
                        docs=i.top_level_docs if i.top_level_docs is not None else i.docs_count,
                        size=i.store_bytes,
                        primary_size=i.pri_store_bytes,
                        created_at=i.created_at_es,
                        lifecycle_phase=(i.lifecycle or {}).get("phase"),
                        lifecycle_error=i.lifecycle_error,
                    )
                    for i in indices.get((f.cluster_id, f.key), [])[:200]
                ],
            )
            for f in mine
        ]
        report_clusters.append(
            ReportCluster(
                id=cluster_id,
                name=cluster.name,
                environment=cluster.environment.name if cluster.environment else "",
                docs=sum(f.docs_count for f in mine),
                size=sum(f.store_bytes for f in mine),
                indices=sum(f.index_count for f in mine),
                patterns=patterns,
                data_streams=[
                    ReportDataStream(
                        name=s.name,
                        template=s.template,
                        lifecycle_policy=s.ilm_policy,
                        backing_indices=s.backing_count,
                        write_index=s.write_index,
                        size=s.store_bytes,
                        newest_document=s.max_timestamp,
                    )
                    for s in sorted(cluster_streams, key=lambda s: s.name)
                ],
                objects=sorted(found, key=lambda o: (o.kind, o.name)),
            )
        )
    requests = [
        ReportRequest.model_validate(r, from_attributes=True)
        for r in await db.scalars(
            select(OnboardingRequest)
            .where(OnboardingRequest.project_id == project.id)
            .order_by(OnboardingRequest.created_at.desc())
        )
    ]
    members = len(
        list(await db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id == project.id)))
    )
    newest = [s.max_timestamp for s in streams.values() if s.max_timestamp]
    return ProjectReport(
        id=project.id,
        slug=slug,
        name=project.name,
        team=project.team,
        description=project.description,
        criticality=project.criticality,
        classification=project.classification,
        contacts=list(project.contacts or []),
        directory_groups=list(project.directory_groups or []),
        members=members,
        retired_at=project.retired_at,
        retired_by=project.retired_by,
        generated_at=datetime.now(UTC),
        docs=sum(c.docs for c in report_clusters),
        size=sum(c.size for c in report_clusters),
        indices=sum(c.indices for c in report_clusters),
        indexing_rate=round(sum(f.indexing_rate or 0 for f in families), 3),
        search_rate=round(sum(f.search_rate or 0 for f in families), 3),
        newest_document=max(newest) if newest else None,
        clusters=report_clusters,
        requests=requests,
        can_delete_script=admin and project.retired_at is not None,
    )


@router.get("/{project_id}/report")
async def project_report(project_id: int, db: DbSession, user: AnyUser) -> ProjectReport:
    project = await _project(db, user, project_id)
    return await build_report(db, project, "admin" in (user.roles or []))


def delete_script(report: ProjectReport, active_keys: dict[int, list[str]]) -> str:
    """Kibana Dev Tools requests that delete everything the project has: data first, then what made it, then
    its access. Objects that other projects may share are listed as comments, not deleted."""
    lines = [
        f"# ES Manager: delete everything project {report.slug} has ({report.name})",
        f"# Written {report.generated_at:%Y-%m-%d %H:%M} UTC. The project was retired on "
        f"{report.retired_at:%Y-%m-%d}."
        if report.retired_at
        else "",
        "#",
        "# READ EVERY LINE BEFORE YOU RUN IT. This deletes data; nothing brings it back without a snapshot.",
        "# ES Manager never runs it. Take a snapshot first if anyone may need the data again.",
        "",
    ]
    for cluster in report.clusters:
        lines += [
            f"# ======== Cluster {cluster.name} ({cluster.environment}): {cluster.docs:,} documents, "
            f"{cluster.size / 1024**3:.2f} GB in {cluster.indices} indices",
            "",
        ]
        streams = [s.name for s in cluster.data_streams]
        if streams:
            lines.append("# Data streams, with all their backing indices")
            lines += [f"DELETE _data_stream/{name}" for name in streams]
            lines.append("")
        standalone = [i.name for p in cluster.patterns for i in p.index_list if not i.data_stream]
        if standalone:
            lines.append("# Indices")
            lines += [f"DELETE /{name}" for name in standalone]
            lines.append("")
        order = ("index_template", "legacy_template", "component_template", "ilm_policy", "ingest_pipeline")
        paths = {
            "index_template": "_index_template",
            "legacy_template": "_template",
            "component_template": "_component_template",
            "ilm_policy": "_ilm/policy",
            "ingest_pipeline": "_ingest/pipeline",
            "role_mapping": "_security/role_mapping",
            "role": "_security/role",
        }
        for kind in (*order, "role_mapping", "role"):
            rows = [o for o in cluster.objects if o.kind == kind]
            if not rows:
                continue
            lines.append(f"# {kind.replace('_', ' ')}s")
            for o in rows:
                if o.managed:
                    lines.append(f"DELETE {paths[kind]}/{o.name}")
                else:
                    lines.append(
                        f"# not deleted (not made by ES Manager for this project): {o.name}, {o.why}"
                    )
            lines.append("")
        keys = active_keys.get(cluster.id) or []
        if keys:
            lines += ["# API keys ES Manager made for the project", "DELETE _security/api_key"]
            lines += [json.dumps({"ids": keys}, indent=2), ""]
    return "\n".join(line for line in lines if line is not None) + "\n"


@router.get("/{project_id}/report/delete-script")
async def report_delete_script(
    project_id: int, request: Request, db: DbSession, admin: AdminUser
) -> Response:
    """For a retired project: a script that deletes all it has, for the DBA team to review and run."""
    project = await _project(db, admin, project_id)
    if project.retired_at is None:
        raise HTTPException(status.HTTP_409_CONFLICT, t("Only a retired project has a delete script"))
    report = await build_report(db, project, True)
    keys: dict[int, list[str]] = {}
    for row in await db.scalars(
        select(EsObject).where(
            EsObject.cluster_id.in_([c.id for c in report.clusters]),
            EsObject.kind == "api_key",
            EsObject.deleted_at.is_(None),
        )
    ):
        meta = (row.body or {}).get("metadata") or {}
        if meta.get("managed_by") == "esm" and meta.get("project") == project.slug:
            keys.setdefault(row.cluster_id, []).append(row.name)  # collected keys are active ones, by id
    record(
        db,
        "project.delete_script",
        user=admin,
        target_type="project",
        target_id=project.id,
        details={"slug": project.slug},
        ip=client_ip(request),
    )
    await db.commit()
    return Response(
        delete_script(report, keys),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="delete-{project.slug}.txt"'},
    )
