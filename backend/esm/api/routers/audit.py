"""Who did what: requests per user and API key, the audit events kept one by one, and one principal's view.

Everything is read from the telemetry store (esm-audit-activity, esm-audit-events); the audit reader in
the worker fills it from each environment's audit log stream.
"""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from esm.api.deps import AdminUser, DbSession, ViewerUser, client_ip
from esm.api.routers.fleet import RangeName
from esm.audit import explorer
from esm.audit.describe import describe_doc
from esm.audit.principals import projects_of
from esm.db.models import AuditPrincipal, AuditSource, Cluster, EsFamily, EsObject, PrincipalProject, Project
from esm.i18n import t
from esm.portal_audit import record
from esm.telemetry.config import SETTING as TELEMETRY_SETTING
from esm.telemetry.config import load_setting
from esm.telemetry.reader import time_window
from esm.telemetry.store import TelemetryStore

router = APIRouter(prefix="/api/audit", tags=["audit"])


class ProjectLinkOut(BaseModel):
    id: int
    slug: str
    name: str
    source: str  # assigned | metadata | role | directory
    detail: str


class AuditStatus(BaseModel):
    telemetry: bool
    sources: int
    clusters: list[int]  # clusters whose audit events are read
    newest_event_at: datetime | None
    problems: list[str]


class CategoryRow(BaseModel):
    category: str
    requests: int
    denied: int
    failed: int


class Timeline(BaseModel):
    interval: str
    timestamps: list[int]
    series: dict[str, list[int]]  # category -> requests per bucket
    refused: list[int]  # denied or failed requests per bucket


class PrincipalRow(BaseModel):
    key: str
    name: str
    type: str | None
    realm: str | None
    owner: str | None
    requests: int
    categories: dict[str, int]
    denied: int
    failed: int
    last_seen: datetime | None
    clusters: list[str]
    ips: list[str]
    project: ProjectLinkOut | None


class TargetRow(BaseModel):
    cluster_id: int
    cluster: str
    family_key: str
    family_id: int | None
    name: str
    project: str | None
    requests: int
    principals: int
    categories: dict[str, int]
    refused: int


class PatternRow(BaseModel):
    name: str
    requests: int
    principals: int


class AuditSummary(BaseModel):
    configured: bool
    error: str | None = None
    requests: int = 0
    denied: int = 0
    failed: int = 0
    categories: list[CategoryRow] = Field(default_factory=list)
    timeline: Timeline | None = None
    principals: list[PrincipalRow] = Field(default_factory=list)
    targets: list[TargetRow] = Field(default_factory=list)
    patterns: list[PatternRow] = Field(default_factory=list)


class AuditEventOut(BaseModel):
    id: str
    ts: datetime
    cluster_id: int
    cluster: str
    environment: str | None
    kind: str
    outcome: str
    category: str | None
    event_action: str | None
    action: str | None
    principal: dict[str, Any]
    run_by: str | None
    origin: dict[str, Any]
    indices: list[str]
    summary: str
    change: dict[str, Any] | None
    automatic: bool
    url_path: str | None
    method: str | None
    opaque_id: str | None
    request_id: str | None


class EventsPage(BaseModel):
    configured: bool
    error: str | None = None
    events: list[AuditEventOut] = Field(default_factory=list)
    next: str | None = None


class SeenIn(BaseModel):
    cluster_id: int
    cluster: str
    first_seen_at: datetime
    last_seen_at: datetime
    last_ip: str | None
    last_denied_at: datetime | None
    last_failed_at: datetime | None
    roles: list[str]
    realm: str | None


class AccountOut(BaseModel):
    """What the cluster says about this user or API key (from collection)."""

    cluster_id: int
    cluster: str
    details: dict[str, Any]


class ActionRow(BaseModel):
    action: str
    category: str | None
    requests: int
    denied: int
    failed: int


class IpRow(BaseModel):
    ip: str
    requests: int
    last_seen: datetime | None


class PrincipalDetail(BaseModel):
    configured: bool
    error: str | None = None
    key: str
    name: str
    type: str | None
    owner: str | None
    project: ProjectLinkOut | None
    seen: list[SeenIn]
    accounts: list[AccountOut]
    requests: int = 0
    denied: int = 0
    failed: int = 0
    timeline: Timeline | None = None
    actions: list[ActionRow] = Field(default_factory=list)
    targets: list[TargetRow] = Field(default_factory=list)
    ips: list[IpRow] = Field(default_factory=list)
    events: list[AuditEventOut] = Field(default_factory=list)


class AssignIn(BaseModel):
    project_id: int | None  # None: no assignment (the project is found from metadata and roles again)


async def _store(request: Request, db: AsyncSession) -> TelemetryStore | None:
    store: TelemetryStore | None = await request.app.state.telemetry.store(db)
    return store


async def _filters(
    db: AsyncSession,
    range_name: str,
    *,
    cluster_id: int | None,
    environment: str | None,
    principal: str | None = None,
    project_id: int | None = None,
    category: str | None = None,
    outcome: str | None = None,
) -> explorer.Filters:
    start, end = time_window(range_name)
    families = None
    if project_id is not None:
        families = list(
            await db.scalars(
                select(EsFamily.key).where(EsFamily.project_id == project_id, EsFamily.deleted_at.is_(None))
            )
        ) or ["-"]  # a project without index patterns: nothing is its data
    return explorer.Filters(
        start=start,
        end=end,
        cluster_ids=[cluster_id] if cluster_id is not None else None,
        environment=environment,
        principal=principal,
        families=families,
        category=category,
        outcome=outcome,
    )


def _link(found: Any) -> ProjectLinkOut | None:
    return ProjectLinkOut(**found.__dict__) if found else None


async def _clusters(db: AsyncSession) -> dict[int, Cluster]:
    return {c.id: c for c in await db.scalars(select(Cluster))}


async def _targets(
    db: AsyncSession, rows: list[dict[str, Any]], clusters: dict[int, Cluster]
) -> list[TargetRow]:
    keys = {(r["cluster_id"], r["family_key"]) for r in rows}
    families: dict[tuple[int, str], EsFamily] = {}
    if keys:
        for fam in await db.scalars(
            select(EsFamily).where(
                EsFamily.cluster_id.in_({k[0] for k in keys}), EsFamily.key.in_({k[1] for k in keys})
            )
        ):
            families[(fam.cluster_id, fam.key)] = fam
    slugs = (
        {pid: slug for pid, slug in await db.execute(select(Project.id, Project.slug))} if families else {}
    )
    out = []
    for row in rows:
        family = families.get((row["cluster_id"], row["family_key"]))
        cluster = clusters.get(row["cluster_id"])
        out.append(
            TargetRow(
                cluster_id=row["cluster_id"],
                cluster=cluster.name if cluster else "?",
                family_key=row["family_key"],
                family_id=family.id if family else None,
                name=family.name if family else row["family_key"].split(":", 1)[-1],
                project=slugs.get(family.project_id) if family and family.project_id else None,
                requests=row["requests"],
                principals=row.get("principals", 0),
                categories=row["categories"],
                refused=row.get("refused", row.get("denied", 0)),
            )
        )
    return out


def _event_out(hit: dict[str, Any], clusters: dict[int, Cluster]) -> AuditEventOut:
    doc = hit["_source"]
    cluster_id = int((doc.get("cluster") or {}).get("id") or 0)
    cluster = clusters.get(cluster_id)
    return AuditEventOut(
        id=hit["_id"],
        ts=doc["@timestamp"],
        cluster_id=cluster_id,
        cluster=cluster.name if cluster else (doc.get("cluster") or {}).get("slug") or "?",
        environment=doc.get("env"),
        kind=doc.get("kind") or "?",
        outcome=doc.get("outcome") or "?",
        category=doc.get("category"),
        event_action=doc.get("event_action"),
        action=doc.get("action"),
        principal=doc.get("principal") or {},
        run_by=doc.get("run_by"),
        origin=doc.get("origin") or {},
        indices=doc.get("indices") or [],
        summary=describe_doc(doc).render(),  # in the reader's language, from the event's own fields
        change=doc.get("change"),
        automatic=bool(doc.get("automatic")),
        url_path=(doc.get("url") or {}).get("path"),
        method=(doc.get("http") or {}).get("method"),
        opaque_id=doc.get("opaque_id"),
        request_id=(doc.get("request") or {}).get("id"),
    )


@router.get("/status")
async def audit_status(db: DbSession, _: ViewerUser) -> AuditStatus:
    """Is who-did-what set up, and is it current? (The pages say so when it is not.)"""
    sources = list(await db.scalars(select(AuditSource).where(AuditSource.enabled.is_(True))))
    clusters: set[int] = set()
    problems = []
    for source in sources:
        clusters |= {int(c) for c in (source.stats or {}).get("clusters", {})}
        if source.status == "error":
            problems.append(source.status_message or t("An audit log source cannot be read."))
    newest = max((s.last_event_at for s in sources if s.last_event_at), default=None)
    return AuditStatus(
        telemetry=bool(await load_setting(db, TELEMETRY_SETTING)),
        sources=len(sources),
        clusters=sorted(clusters),
        newest_event_at=newest,
        problems=problems,
    )


@router.get("/summary")
async def audit_summary(
    request: Request,
    db: DbSession,
    _: ViewerUser,
    range: RangeName = "24h",
    cluster_id: int | None = None,
    environment: str | None = None,
    principal: str | None = None,
    project_id: int | None = None,
    category: str | None = None,
    outcome: str | None = None,
) -> AuditSummary:
    store = await _store(request, db)
    if store is None:
        return AuditSummary(configured=False)
    filters = await _filters(
        db,
        range,
        cluster_id=cluster_id,
        environment=environment,
        principal=principal,
        project_id=project_id,
        category=category,
        outcome=outcome,
    )
    interval = explorer.interval_for(filters.start, filters.end)
    try:
        data = await store.search("audit-activity", explorer.summary_query(filters, interval))
    except Exception as exc:
        return AuditSummary(configured=True, error=str(exc)[:300])
    parsed = explorer.parse_summary(data)
    clusters = await _clusters(db)
    links = await projects_of(db, [p["key"] for p in parsed["principals"]])
    return AuditSummary(
        configured=True,
        requests=parsed["requests"],
        denied=parsed["denied"],
        failed=parsed["failed"],
        categories=[CategoryRow(**c) for c in parsed["categories"]],
        timeline=Timeline(interval=interval, **parsed["timeline"]),
        principals=[
            PrincipalRow(
                **{k: v for k, v in p.items() if k != "cluster_ids"},
                clusters=[clusters[c].name for c in p["cluster_ids"] if c in clusters],
                project=_link(links.get(p["key"])),
            )
            for p in parsed["principals"]
        ],
        targets=await _targets(db, parsed["targets"], clusters),
        patterns=[PatternRow(**p) for p in parsed["patterns"]],
    )


@router.get("/events")
async def audit_events(
    request: Request,
    db: DbSession,
    _: ViewerUser,
    range: RangeName = "7d",
    cluster_id: int | None = None,
    environment: str | None = None,
    principal: str | None = None,
    project_id: int | None = None,
    kind: str | None = Query(default=None, pattern="^(security|admin|denied|failed|run_as)$"),
    q: str | None = Query(default=None, max_length=200),
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> EventsPage:
    """Security changes, admin actions, refused requests and failed sign-ins, newest first."""
    store = await _store(request, db)
    if store is None:
        return EventsPage(configured=False)
    filters = await _filters(
        db, range, cluster_id=cluster_id, environment=environment, principal=principal, project_id=project_id
    )
    after = explorer.decode_cursor(cursor) if cursor else None
    body = explorer.events_query(filters, kind=kind, text=q, size=limit + 1, after=after)
    try:
        data = await store.search("audit-events", body)
    except Exception as exc:
        return EventsPage(configured=True, error=str(exc)[:300])
    hits = data.get("hits", {}).get("hits", [])
    clusters = await _clusters(db)
    events = [_event_out(hit, clusters) for hit in hits[:limit]]
    following = explorer.encode_cursor(hits[limit - 1]["sort"]) if len(hits) > limit else None
    return EventsPage(configured=True, events=events, next=following)


async def _accounts(db: AsyncSession, key: str, clusters: dict[int, Cluster]) -> list[AccountOut]:
    kind, _, name = key.partition(":")
    if kind not in ("user", "apikey"):
        return []
    rows = await db.scalars(
        select(EsObject).where(
            EsObject.kind == ("user" if kind == "user" else "api_key"),
            EsObject.name == name,
            EsObject.deleted_at.is_(None),
        )
    )
    keep = {
        "user": ("full_name", "email", "roles", "enabled", "metadata"),
        "apikey": ("name", "username", "realm", "creation", "expiration", "metadata", "invalidated"),
    }[kind]
    out = []
    for row in rows:
        details = {k: row.body.get(k) for k in keep if row.body.get(k) is not None}
        if kind == "apikey":
            details["role_descriptors"] = sorted((row.body.get("role_descriptors") or {}).keys())
        cluster = clusters.get(row.cluster_id)
        out.append(
            AccountOut(cluster_id=row.cluster_id, cluster=cluster.name if cluster else "?", details=details)
        )
    return out


@router.get("/principals/{key:path}")
async def principal_detail(
    key: str,
    request: Request,
    db: DbSession,
    _: ViewerUser,
    range: RangeName = "7d",
    cluster_id: int | None = None,
) -> PrincipalDetail:
    clusters = await _clusters(db)
    seen_rows = list(await db.scalars(select(AuditPrincipal).where(AuditPrincipal.key == key)))
    links = await projects_of(db, [key])
    newest = max(seen_rows, key=lambda r: r.last_seen_at, default=None)
    detail = PrincipalDetail(
        configured=False,
        key=key,
        name=newest.name if newest else key.split(":", 1)[-1],
        type=newest.type if newest else None,
        owner=newest.owner if newest else None,
        project=_link(links.get(key)),
        seen=[
            SeenIn(
                cluster_id=r.cluster_id,
                cluster=clusters[r.cluster_id].name if r.cluster_id in clusters else "?",
                first_seen_at=r.first_seen_at,
                last_seen_at=r.last_seen_at,
                last_ip=r.last_ip,
                last_denied_at=r.last_denied_at,
                last_failed_at=r.last_failed_at,
                roles=r.roles or [],
                realm=r.realm,
            )
            for r in sorted(seen_rows, key=lambda r: r.last_seen_at, reverse=True)
        ],
        accounts=await _accounts(db, key, clusters),
    )
    store = await _store(request, db)
    if store is None:
        return detail
    detail.configured = True
    filters = await _filters(db, range, cluster_id=cluster_id, environment=None, principal=key)
    interval = explorer.interval_for(filters.start, filters.end)
    try:
        data = await store.search("audit-activity", explorer.principal_query(filters, interval))
        events = await store.search(
            "audit-events", explorer.events_query(filters, kind=None, text=None, size=20, after=None)
        )
    except Exception as exc:
        detail.error = str(exc)[:300]
        return detail
    parsed = explorer.parse_principal(data)
    detail.requests, detail.denied, detail.failed = parsed["requests"], parsed["denied"], parsed["failed"]
    detail.timeline = Timeline(interval=interval, **parsed["timeline"])
    detail.actions = [ActionRow(**a) for a in parsed["actions"]]
    detail.targets = await _targets(db, parsed["targets"], clusters)
    detail.ips = [IpRow(**i) for i in parsed["ips"]]
    detail.events = [_event_out(hit, clusters) for hit in events.get("hits", {}).get("hits", [])]
    return detail


@router.put("/principals/{key:path}/project")
async def assign_principal(
    key: str, body: AssignIn, request: Request, db: DbSession, admin: AdminUser
) -> ProjectLinkOut | None:
    """Say which project an application's user or API key belongs to (wins over metadata and roles)."""
    if not key or len(key) > 300:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, t("Unknown principal"))
    current = await db.get(PrincipalProject, key)
    if body.project_id is None:
        if current:
            await db.delete(current)
    else:
        if await db.get(Project, body.project_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, t("Project not found"))
        if current:
            current.project_id, current.assigned_by = body.project_id, admin.username
        else:
            db.add(PrincipalProject(key=key, project_id=body.project_id, assigned_by=admin.username))
    record(
        db,
        "principal.assign",
        user=admin,
        target_type="principal",
        target_id=key,
        details={"project_id": body.project_id},
        ip=client_ip(request),
    )
    await db.commit()
    return _link((await projects_of(db, [key])).get(key))
