"""The cluster report of one cluster (and its self-contained page), the naming rule it groups by, and Scan
now: a collection of the cluster at once, run by the worker."""

from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from esm import ownership
from esm.api.deps import AdminUser, AppSettings, DbSession, ViewerUser, client_ip
from esm.api.routers.fleet import get_cluster_or_404
from esm.db.models import Cluster, ClusterScan
from esm.i18n import language, t
from esm.portal_audit import record
from esm.reports import cluster_report
from esm.reports.es_index_report import render_html
from esm.reports.naming import Naming, load_naming, save_naming
from esm.telemetry.store import TelemetryStore

router = APIRouter(prefix="/api", tags=["cluster report"])


# ------------------------------------------------------------------ the report
class ReportOwner(BaseModel):
    id: int
    name: str
    slug: str


class ReportMember(BaseModel):
    index: str
    health: str
    status: str
    pri: int
    rep: int
    shards: int
    docs: int
    store_bytes: int
    pri_store_bytes: int
    created: str
    month: str | None
    month_src: str | None


class ReportPatternRow(BaseModel):
    pattern: str
    system: str
    subsystem: str
    granularity: str  # daily | weekly | monthly | yearly | rollover | no date | mixed | data stream
    index_count: int
    pri_shards: int
    rep_shards: int
    total_shards: int
    docs: int
    store_bytes: int
    pri_store_bytes: int
    avg_index_bytes: int
    avg_pri_index_bytes: int
    avg_pri_shard_bytes: int
    max_index_bytes: int
    pct: float
    health: str
    health_counts: dict[str, int]
    closed: int
    replicas: list[int]
    first: str
    last: str
    first_created: str
    last_created: str
    owners: list[ReportOwner]
    unowned: int
    members: list[ReportMember]


class ReportSystem(BaseModel):
    system: str
    patterns: list[str]
    pattern_count: int
    index_count: int
    pri_shards: int
    rep_shards: int
    total_shards: int
    docs: int
    store_bytes: int
    pri_store_bytes: int
    avg_index_bytes: int
    pct: float
    owners: list[ReportOwner]
    unowned: int


class ReportTotals(BaseModel):
    index_count: int
    pri_shards: int
    rep_shards: int
    total_shards: int
    docs: int
    store_bytes: int
    pri_store_bytes: int
    patterns: int
    systems: int
    avg_index_bytes: int


class ReportBySystem(BaseModel):
    s: int  # size with replicas
    p: int  # primary size
    n: int  # indices


class ReportPeriod(BaseModel):
    period: str  # YYYY-MM or YYYY
    store_bytes: int
    pri_store_bytes: int
    index_count: int
    docs: int
    by_system: dict[str, ReportBySystem]
    partial: bool
    cumulative_bytes: int
    change_pct: float | None
    months: int | None = None  # a year: its complete months


class ReportUndated(BaseModel):
    index_count: int
    store_bytes: int


class ReportTimeline(BaseModel):
    months: list[ReportPeriod]
    years: list[ReportPeriod]
    undated: ReportUndated
    sources: dict[str, int]  # name | created: how many indices took their month from it


class ReportSnapshot(BaseModel):
    time: str  # UTC
    store_bytes: int
    index_count: int | None


class ReportNode(BaseModel):
    node: str
    host: str
    ip: str
    shards: int
    indices_bytes: int
    used_bytes: int
    avail_bytes: int
    total_bytes: int
    limit_bytes: int  # what it may use before the low watermark
    limit_pct: float | None
    percent: float


class ReportWatermark(BaseModel):
    kind: Literal["ratio", "bytes", "off"]
    pct: float | None
    free_bytes: int | None
    headroom_bytes: int | None  # 8.5+: a large disk keeps at most this much free
    explicit: bool | None


class ClusterHealthDisk(BaseModel):
    status: str | None
    nodes: int | None
    data_nodes: int | None
    active_primary_shards: int | None
    active_shards: int | None
    relocating_shards: int | None
    initializing_shards: int | None
    unassigned_shards: int | None
    active_shards_percent: float | None
    disk_nodes: list[ReportNode]
    disk_total: int
    disk_used: int
    headroom_bytes: int
    watermark: ReportWatermark
    growth_per_day: float | None
    growth_method: str | None  # measured | data_per_month
    growth_basis: int | None  # days measured, or complete months
    runway_days: int | None
    warnings: list[str]


class ReportMeta(BaseModel):
    cluster_name: str
    es_version: str
    source: str
    generated: str  # UTC
    timezone: str
    include_system: bool
    separators: str
    explicit_patterns: list[str]
    projects: bool
    history_source: str | None
    history_note: str | None


class SystemLink(BaseModel):
    system: str
    rule_id: int | None  # a system rule gives it to a project
    rule_project_id: int | None
    rule_project: str | None
    suggest_project_id: int | None  # no rule: a project with the same name or alias
    suggest_project: str | None


class ClusterReport(BaseModel):
    meta: ReportMeta
    totals: ReportTotals
    groups: list[ReportPatternRow]
    systems: list[ReportSystem]
    timeline: ReportTimeline
    history: list[ReportSnapshot]
    cluster: ClusterHealthDisk | None
    links: list[SystemLink]
    collected_at: datetime | None  # the index statistics it is built from


async def _store(request: Request, db: DbSession) -> TelemetryStore | None:
    store: TelemetryStore | None = await request.app.state.telemetry.store(db)
    return store


def _portal(settings: AppSettings) -> str:
    return f"ES Manager · {settings.portal_name}" if settings.portal_name else "ES Manager"


async def _payload(
    request: Request, db: DbSession, settings: AppSettings, cluster: Cluster
) -> dict[str, Any]:
    return await cluster_report.build(db, await _store(request, db), cluster, portal=_portal(settings))


@router.get("/clusters/{cluster_id}/report")
async def get_report(
    cluster_id: int, request: Request, db: DbSession, settings: AppSettings, _: ViewerUser
) -> ClusterReport:
    """Every index of the cluster by system and pattern, from what ES Manager collected."""
    cluster = await get_cluster_or_404(db, cluster_id)
    return ClusterReport.model_validate(await _payload(request, db, settings, cluster))


@router.get("/clusters/{cluster_id}/report.html")
async def report_page(
    cluster_id: int, request: Request, db: DbSession, settings: AppSettings, _: ViewerUser
) -> Response:
    """The report as one self-contained page, in the reader's language: it opens anywhere, offline."""
    cluster = await get_cluster_or_404(db, cluster_id)
    payload = await _payload(request, db, settings, cluster)
    payload.pop("links", None)
    payload.pop("collected_at", None)
    page = render_html(payload, cluster_report.page_strings(), language())
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    return Response(
        page,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="index-report-{cluster.slug}-{stamp}.html"'},
    )


# ------------------------------------------------------------------ the naming rule
class NamingIn(BaseModel):
    separators: str = Field(default="-_", min_length=1, max_length=5)
    patterns: list[str] = Field(default_factory=list, max_length=100)
    include_system: bool = False

    @field_validator("separators")
    @classmethod
    def _separators(cls, value: str) -> str:
        if any(c.isalnum() or c.isspace() or c in "*,." for c in value) or len(set(value)) != len(value):
            raise ValueError(t("Separators are characters such as - and _ (not letters, digits, . or *)"))
        return value

    @field_validator("patterns")
    @classmethod
    def _patterns(cls, value: list[str]) -> list[str]:
        out = [p.strip() for p in value if p.strip()]
        for pattern in out:
            if len(pattern) > 200 or any(c.isspace() or c == "," for c in pattern) or not pattern.strip("*"):
                raise ValueError(t("{pattern} is not an index pattern, e.g. aaa_legacy*", pattern=pattern))
        return out


class NamingOut(BaseModel):
    separators: str
    patterns: list[str]
    include_system: bool


def _naming_out(naming: Naming) -> NamingOut:
    return NamingOut(**naming.as_dict())


@router.get("/report-naming")
async def get_naming(db: DbSession, _: ViewerUser) -> NamingOut:
    """How the report groups indices: system = first word, subsystem = second word."""
    return _naming_out(await load_naming(db))


@router.put("/report-naming")
async def put_naming(body: NamingIn, request: Request, db: DbSession, admin: AdminUser) -> NamingOut:
    naming = Naming(body.separators, tuple(body.patterns), body.include_system)
    await save_naming(db, naming, admin.username)
    await db.flush()
    await ownership.assign_owners(db)  # system rules follow the separators
    record(db, "report.naming", user=admin, details=naming.as_dict(), ip=client_ip(request))
    await db.commit()
    return _naming_out(naming)


# ------------------------------------------------------------------ Scan now
ScanKind = Literal["health", "nodes", "indices", "objects", "security", "components", "usage", "audit"]


class ScanIn(BaseModel):
    # Which scan buttons; none: everything but field usage and the audit logs.
    kinds: list[ScanKind] = Field(default_factory=list, max_length=8)


class ScanOut(BaseModel):
    id: int
    cluster_id: int
    status: Literal["requested", "running", "done", "failed"]
    kinds: list[str]  # empty: everything but field usage and the audit logs
    requested_by: str | None
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    jobs: dict[str, Any]  # job: {"ok": bool, "error"?: str}
    error: str | None


def _scan_out(scan: ClusterScan) -> ScanOut:
    return ScanOut.model_validate(scan, from_attributes=True)


async def _open_scan(db: DbSession, cluster_id: int) -> ClusterScan | None:
    return await db.scalar(
        select(ClusterScan).where(
            ClusterScan.cluster_id == cluster_id, ClusterScan.status.in_(("requested", "running"))
        )
    )


@router.post("/clusters/{cluster_id}/scans", status_code=status.HTTP_201_CREATED)
async def request_scan(
    cluster_id: int,
    request: Request,
    response: Response,
    db: DbSession,
    user: ViewerUser,
    body: ScanIn | None = None,
) -> ScanOut:
    """Read the cluster now: the parts asked for (none: everything but field usage and the audit logs). One
    scan at a time per cluster: a scan already under way is given back."""
    cluster = await get_cluster_or_404(db, cluster_id)
    if not cluster.enabled or cluster.collector.kind != "central":
        raise HTTPException(
            status.HTTP_409_CONFLICT, t("This portal does not collect {cluster}", cluster=cluster.name)
        )
    found = await _open_scan(db, cluster_id)
    if found is not None:
        response.status_code = status.HTTP_200_OK
        return _scan_out(found)
    kinds = sorted(set(body.kinds)) if body else []
    scan = ClusterScan(cluster_id=cluster_id, requested_by=user.username, kinds=kinds)
    db.add(scan)
    try:
        await db.flush()
    except IntegrityError:  # asked twice at once: the first one stands
        await db.rollback()
        found = await _open_scan(db, cluster_id)
        if found is None:
            raise
        response.status_code = status.HTTP_200_OK
        return _scan_out(found)
    record(
        db,
        "cluster.scan",
        user=user,
        target_type="cluster",
        target_id=cluster_id,
        details={"cluster": cluster.name, "kinds": kinds or ["everything"]},
        ip=client_ip(request),
    )
    await db.commit()
    await db.refresh(scan)
    return _scan_out(scan)


@router.get("/clusters/{cluster_id}/scans")
async def recent_scans(cluster_id: int, db: DbSession, _: ViewerUser) -> list[ScanOut]:
    """The last 50 scans of the cluster, newest first: when each part was last scanned, and by whom."""
    await get_cluster_or_404(db, cluster_id)
    scans = await db.scalars(
        select(ClusterScan)
        .where(ClusterScan.cluster_id == cluster_id)
        .order_by(ClusterScan.requested_at.desc(), ClusterScan.id.desc())
        .limit(50)
    )
    return [_scan_out(scan) for scan in scans]


@router.get("/clusters/{cluster_id}/scans/latest")
async def latest_scan(cluster_id: int, db: DbSession, _: ViewerUser) -> ScanOut | None:
    await get_cluster_or_404(db, cluster_id)
    scan = await db.scalar(
        select(ClusterScan)
        .where(ClusterScan.cluster_id == cluster_id)
        .order_by(ClusterScan.requested_at.desc(), ClusterScan.id.desc())
        .limit(1)
    )
    return _scan_out(scan) if scan else None
