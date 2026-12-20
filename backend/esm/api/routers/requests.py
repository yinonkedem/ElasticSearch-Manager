"""Onboarding requests: a team asks, the DBA team reviews and approves, and the portal sets it up.

draft -> submitted -> in_review <-> changes_requested -> approved -> provisioning -> active
(or rejected / cancelled). Approval makes a provisioning plan for one cluster. The plan is dry run with the
portal's read-only account, then applied with an elevated account entered for that one apply (never
stored), or exported as a script the DBA runs. Either way the portal checks the cluster and marks it set up.
"""

import json
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from esm import i18n
from esm.api.access import member_projects, sees_everything
from esm.api.deps import AdminUser, AnyUser, AppSettings, DbSession, RequesterUser, client_ip
from esm.auth.rbac import ADMIN
from esm.clusters import cluster_connection, connection, secret_box
from esm.config import Settings
from esm.crypto import MasterKeyMissing
from esm.db.models import (
    Cluster,
    EsObject,
    OnboardingRequest,
    Project,
    ProjectMember,
    ProvisioningPlan,
    RequestActivity,
    User,
)
from esm.es.client import ESClient, ESError, ESUnavailable
from esm.i18n import N_, t
from esm.onboarding import guide, plan, provision, service
from esm.onboarding.changes import form_changes
from esm.onboarding.form import FieldSpec, RequestForm, RetireInfo, UseCase
from esm.onboarding.infer import infer, sample_size
from esm.onboarding.recommend import Overrides
from esm.portal_audit import record

router = APIRouter(prefix="/api", tags=["requests"])
# A request's status in a sentence: "This request is in review: it cannot do that now".
STATUS_WORDS = {
    "draft": N_("a draft"),
    "submitted": N_("waiting for review"),
    "in_review": N_("in review"),
    "changes_requested": N_("sent back for changes"),
    "approved": N_("approved"),
    "provisioning": N_("being set up"),
    "active": N_("set up"),
    "rejected": N_("rejected"),
    "cancelled": N_("cancelled"),
}

Status = Literal[
    "draft",
    "submitted",
    "in_review",
    "changes_requested",
    "approved",
    "provisioning",
    "active",
    "rejected",
    "cancelled",
]
Action = Literal["submit", "start_review", "request_changes", "reject", "cancel"]
# action -> (statuses it may start from, admin only, comment required, resulting status)
TRANSITIONS: dict[str, tuple[frozenset[str], bool, bool, str]] = {
    "submit": (service.EDITABLE, False, False, "submitted"),
    "start_review": (frozenset({"submitted"}), True, False, "in_review"),
    "request_changes": (frozenset({"submitted", "in_review", "approved"}), True, True, "changes_requested"),
    "reject": (
        frozenset({"submitted", "in_review", "changes_requested", "approved"}),
        True,
        True,
        "rejected",
    ),
    "cancel": (service.EDITABLE | service.UNDER_REVIEW | {"approved"}, False, False, "cancelled"),
}
APPROVABLE = frozenset({"submitted", "in_review", "approved", "provisioning"})


# ------------------------------------------------------------------ schemas
class RequestIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    form: RequestForm


Kind = Literal["new", "change", "retire"]


class RequestSummary(BaseModel):
    id: int
    number: str
    kind: Kind
    status: Status
    title: str
    project_slug: str | None
    project_id: int | None
    requested_by: str | None
    datasets: int
    target_cluster: str | None
    created_at: datetime
    updated_at: datetime | None
    submitted_at: datetime | None


class ActivityOut(BaseModel):
    id: int
    kind: str
    username: str | None
    body: str | None
    from_status: str | None
    to_status: str | None
    created_at: datetime


class StepOut(BaseModel):
    key: str
    kind: str
    name: str
    method: str
    path: str
    title: str
    body: dict[str, Any] | None
    action: str | None  # from the latest dry run: create | update | unchanged | exists | conflict
    reason: str | None
    warning: bool
    changed: list[str]
    current: Any
    result: str | None  # from the latest apply: done | failed | skipped
    result_detail: str | None
    verified: bool | None
    verify_detail: str | None


class PlanOut(BaseModel):
    id: int
    cluster_id: int
    cluster: str
    status: str  # planned | exported | applied | verified | failed
    created_at: datetime
    dry_run_at: str | None
    conflicts: int
    changes: int
    applied_at: datetime | None
    applied_by: str | None
    verified_at: datetime | None
    warnings: list[str]
    steps: list[StepOut]


class ChangeOut(BaseModel):
    scope: str  # project | dataset | access
    key: str  # the answer that changed; "dataset" for a whole dataset, "field" for one of its fields
    change: str  # added | removed | changed
    dataset: str | None
    before: Any
    after: Any


class AccessCluster(BaseModel):
    id: int
    name: str


class RequestOut(RequestSummary):
    form: RequestForm
    overrides: Overrides
    target_cluster_id: int | None
    decided_at: datetime | None
    decided_by: str | None
    missing: list[str]
    activity: list[ActivityOut]
    can_edit: bool
    plan: PlanOut | None
    base_number: str | None = None  # a change or retire request: the request whose setup it starts from
    locked_datasets: list[str] = Field(default_factory=list)  # a change request: datasets set up already
    changes: list[ChangeOut] = Field(default_factory=list)  # a change request: what differs from the setup
    project_retired: bool = False
    # A retire request: the clusters where the portal last saw access ES Manager made for the project.
    access_on: list[AccessCluster] = Field(default_factory=list)


class ProjectRequestIn(BaseModel):
    """A change or retire request for a project, opened by anyone in it (or an admin)."""

    kind: Literal["change", "retire"]
    title: str | None = Field(default=None, max_length=200)
    retire: RetireInfo | None = None


class SizingOut(BaseModel):
    raw_gb_per_day: float | None
    primary_gb_per_day: float | None
    storage_factor: float
    primary_gb: float
    total_gb: float
    disk_gb: float
    primaries: int
    replicas: int
    rollover_max_age: str | None
    rollover_max_primary_size: str | None
    shards: int
    notes: list[str]


class SetupOut(BaseModel):
    dataset: str
    kind: str
    name: str
    first_index: str | None
    template: str
    patterns: list[str]
    index_mode: str
    dynamic: str
    mapping: dict[str, Any]
    settings: dict[str, Any]
    lifecycle_policy: str | None
    lifecycle: dict[str, Any] | None
    pipeline_name: str | None
    pipeline: dict[str, Any] | None
    sizing: SizingOut
    notes: list[str]


class FitOut(BaseModel):
    cluster_id: int
    cluster: str
    level: Literal["good", "tight", "full"]
    disk_needed_gb: float
    free_disk_gb: float
    shards_needed: int
    shard_headroom: int
    reasons: list[str]


class RecommendationIn(BaseModel):
    cluster_id: int | None = None
    overrides: Overrides | None = None  # admins: try changes before saving them


class RecommendationOut(BaseModel):
    cluster_id: int | None
    cluster: str
    version: str
    license: str | None
    synthetic_source: bool
    disk_gb: float
    shards: int
    setups: list[SetupOut]
    fits: list[FitOut]  # admins only: every cluster, best first


class ApproveIn(BaseModel):
    target_cluster_id: int
    overrides: Overrides = Field(default_factory=Overrides)
    comment: str | None = Field(default=None, max_length=4000)


class TransitionIn(BaseModel):
    action: Action
    comment: str | None = Field(default=None, max_length=4000)


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class AccountIn(BaseModel):
    username: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=1, max_length=1024)


class NewKey(BaseModel):
    name: str | None
    id: str | None
    encoded: str
    expiration: int | None


class ApplyOut(BaseModel):
    plan: PlanOut
    keys: list[NewKey]  # shown once: the portal does not keep them


class ScriptIn(BaseModel):
    format: Literal["devtools", "curl"] = "devtools"


class ScriptOut(BaseModel):
    filename: str
    content: str


class GuideSection(BaseModel):
    title: str
    text: list[str]
    code: list[dict[str, str]]


class InferIn(BaseModel):
    sample: str = Field(min_length=2, max_length=100_000)
    use_case: UseCase = "logs"


class InferOut(BaseModel):
    fields: list[FieldSpec]
    avg_doc_bytes: int


class Counts(BaseModel):
    to_review: int  # admins: submitted or in review
    waiting_on_me: int  # my requests that need my answer


# ------------------------------------------------------------------ helpers
def _is_admin(user: User) -> bool:
    return ADMIN in user.roles


async def _visible(db: AsyncSession, user: User, req: OnboardingRequest) -> bool:
    if sees_everything(user) or req.requested_by == user.id:
        return True
    return req.project_id is not None and req.project_id in await member_projects(db, user)


async def _load(db: AsyncSession, user: User, request_id: int) -> OnboardingRequest:
    req = await db.get(OnboardingRequest, request_id)
    if req is None or not await _visible(db, user, req):
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("No such request"))
    return req


async def _names(db: AsyncSession, rows: list[OnboardingRequest]) -> tuple[dict[int, str], dict[int, str]]:
    user_ids = {r.requested_by for r in rows if r.requested_by}
    cluster_ids = {r.target_cluster_id for r in rows if r.target_cluster_id}
    found_users = await db.execute(select(User.id, User.username).where(User.id.in_(user_ids)))
    found_clusters = await db.execute(select(Cluster.id, Cluster.name).where(Cluster.id.in_(cluster_ids)))
    return {uid: name for uid, name in found_users}, {cid: name for cid, name in found_clusters}


def _summary(req: OnboardingRequest, users: dict[int, str], clusters: dict[int, str]) -> RequestSummary:
    form = req.form or {}
    return RequestSummary(
        id=req.id,
        number=req.number,
        kind=req.kind if req.kind in ("new", "change", "retire") else "new",
        status=req.status,
        title=req.title,
        project_slug=(form.get("project") or {}).get("slug") or None,
        project_id=req.project_id,
        requested_by=users.get(req.requested_by) if req.requested_by else None,
        datasets=len(form.get("datasets") or []),
        target_cluster=clusters.get(req.target_cluster_id) if req.target_cluster_id else None,
        created_at=req.created_at,
        updated_at=req.updated_at,
        submitted_at=req.submitted_at,
    )


async def _latest_plan(db: AsyncSession, req: OnboardingRequest) -> ProvisioningPlan | None:
    return await db.scalar(
        select(ProvisioningPlan)
        .where(ProvisioningPlan.request_id == req.id)
        .order_by(ProvisioningPlan.id.desc())
        .limit(1)
    )


def _steps(row: ProvisioningPlan) -> list[plan.Step]:
    return [plan.Step.from_dict(s) for s in row.steps or []]


def _plan_out(row: ProvisioningPlan, cluster_name: str) -> PlanOut:
    dry = row.dry_run or {}
    checks: dict[str, dict[str, Any]] = dry.get("steps") or {}
    results = {r["key"]: r for r in row.results or []}
    verified = {v["key"]: v for v in row.verification or []}
    steps = []
    for step in _steps(row):
        check, result, check_ok = (
            checks.get(step.key) or {},
            results.get(step.key) or {},
            verified.get(step.key),
        )
        steps.append(
            StepOut(
                key=step.key,
                kind=step.kind,
                name=step.name,
                method=step.method,
                path=step.path,
                title=i18n.render(step.title_msg, fallback=step.title) or step.title,
                body=check.get("body") if check.get("body") is not None else step.body,
                action=check.get("action"),
                reason=i18n.render(check.get("reason")),
                warning=bool(check.get("warning")),
                changed=check.get("changed") or [],
                current=check.get("current"),
                result=result.get("status"),
                result_detail=i18n.render(result.get("detail")),
                verified=check_ok.get("ok") if check_ok else None,
                verify_detail=i18n.render(check_ok.get("detail")) if check_ok else None,
            )
        )
    return PlanOut(
        id=row.id,
        cluster_id=row.cluster_id,
        cluster=cluster_name,
        status=row.status,
        created_at=row.created_at,
        dry_run_at=dry.get("ran_at"),
        conflicts=int(dry.get("conflicts") or 0),
        changes=int(dry.get("changes") or 0),
        applied_at=row.applied_at,
        applied_by=row.applied_by,
        verified_at=row.verified_at,
        warnings=list(row.warnings or []),
        steps=steps,
    )


async def _request_out(db: AsyncSession, req: OnboardingRequest, user: User) -> RequestOut:
    users, clusters = await _names(db, [req])
    form = service.form_of(req)
    activity = (
        await db.scalars(
            select(RequestActivity).where(RequestActivity.request_id == req.id).order_by(RequestActivity.id)
        )
    ).all()
    row = await _latest_plan(db, req)
    plan_out = None
    if row is not None:
        cluster = await db.get(Cluster, row.cluster_id)
        plan_out = _plan_out(row, cluster.name if cluster else str(row.cluster_id))
    can_edit = req.status in service.EDITABLE and (req.requested_by == user.id or _is_admin(user))
    base = await db.get(OnboardingRequest, req.base_request_id) if req.base_request_id else None
    changes = (
        [ChangeOut.model_validate(c.as_dict()) for c in form_changes(service.form_of(base), form)]
        if base is not None and req.kind == "change"
        else []
    )
    project = await db.get(Project, req.project_id) if req.project_id else None
    return RequestOut(
        **_summary(req, users, clusters).model_dump(),
        form=form,
        overrides=service.overrides_of(req),
        target_cluster_id=req.target_cluster_id,
        decided_at=req.decided_at,
        decided_by=req.decided_by,
        missing=await service.problems(db, req, form, user, _is_admin(user)) if can_edit else [],
        activity=[
            ActivityOut(
                id=a.id,
                kind=a.kind,
                username=a.username,
                # ES Manager's own notes are shown in the reader's language; people's comments as written.
                body=i18n.render(a.body) if a.username is None else a.body,
                from_status=a.from_status,
                to_status=a.to_status,
                created_at=a.created_at,
            )
            for a in activity
        ],
        can_edit=can_edit,
        plan=plan_out,
        base_number=base.number if base else None,
        locked_datasets=[d.name for d in service.form_of(base).datasets]
        if base and req.kind == "change"
        else [],
        changes=changes,
        project_retired=bool(project and project.retired_at),
        access_on=[AccessCluster(id=i, name=n) for i, n in await service.access_clusters(db, project)]
        if project is not None and req.kind == "retire"
        else [],
    )


def _es_failure(exc: Exception, who: str) -> HTTPException:
    if isinstance(exc, ESError):
        if exc.status == 401:
            return HTTPException(status.HTTP_400_BAD_REQUEST, t("Elasticsearch rejected {who}.", who=who))
        if exc.status == 403:
            return HTTPException(
                status.HTTP_409_CONFLICT, t("{who} may not do this: {reason}", who=who, reason=exc.reason)
            )
        return HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            f"{exc.error_type}: {exc.reason}",
        )
    return HTTPException(status.HTTP_502_BAD_GATEWAY, t("The cluster did not answer: {exc}", exc=exc))


async def _portal_client(db: AsyncSession, settings: Settings, cluster_id: int) -> tuple[Cluster, ESClient]:
    cluster = await db.get(Cluster, cluster_id)
    if cluster is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("The plan's cluster no longer exists"))
    try:
        conn = cluster_connection(cluster, secret_box(settings))
    except MasterKeyMissing as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    return cluster, ESClient(conn, ca_bundle=settings.ca_bundle)


async def _plan_or_404(db: AsyncSession, req: OnboardingRequest) -> ProvisioningPlan:
    row = await _latest_plan(db, req)
    if row is None:
        raise HTTPException(status.HTTP_409_CONFLICT, t("The request has no plan yet: approve it first"))
    return row


# ------------------------------------------------------------------ requests
@router.get("/requests")
async def list_requests(
    db: DbSession, user: AnyUser, status_filter: Status | None = None, mine: bool = False
) -> list[RequestSummary]:
    query = select(OnboardingRequest).order_by(OnboardingRequest.id.desc())
    if mine or not sees_everything(user):
        projects = await member_projects(db, user) if not mine else set()
        query = query.where(
            or_(OnboardingRequest.requested_by == user.id, OnboardingRequest.project_id.in_(projects))
        )
    if status_filter:
        query = query.where(OnboardingRequest.status == status_filter)
    rows = list((await db.scalars(query.limit(500))).all())
    users, clusters = await _names(db, rows)
    return [_summary(r, users, clusters) for r in rows]


@router.get("/requests/counts")
async def request_counts(db: DbSession, user: AnyUser) -> Counts:
    to_review = 0
    if _is_admin(user):
        to_review = int(
            await db.scalar(
                select(func.count())
                .select_from(OnboardingRequest)
                .where(OnboardingRequest.status.in_(service.UNDER_REVIEW))
            )
            or 0
        )
    waiting = await db.scalar(
        select(func.count())
        .select_from(OnboardingRequest)
        .where(OnboardingRequest.requested_by == user.id, OnboardingRequest.status == "changes_requested")
    )
    return Counts(to_review=to_review, waiting_on_me=int(waiting or 0))


@router.post("/requests", status_code=status.HTTP_201_CREATED)
async def create_request(body: RequestIn, request: Request, db: DbSession, user: RequesterUser) -> RequestOut:
    now = datetime.now(UTC)
    req = OnboardingRequest(
        number=await service.next_number(db, now),
        title=body.title,
        requested_by=user.id,
        form=body.form.model_dump(mode="json"),
        status="draft",
        updated_at=now,
    )
    db.add(req)
    await db.flush()
    record(db, "request.create", user=user, target_type="request", target_id=req.id, ip=client_ip(request))
    await db.commit()
    return await _request_out(db, req, user)


@router.post("/projects/{project_id}/requests", status_code=status.HTTP_201_CREATED)
async def project_request(
    project_id: int, body: ProjectRequestIn, request: Request, db: DbSession, user: AnyUser
) -> RequestOut:
    """A change or retire request, opened by anyone in the project (or an admin). A change starts from the
    project's current setup; a retire request keeps the data: only the DBA team deletes data."""
    project = await db.get(Project, project_id)
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Project not found"))
    if not _is_admin(user) and await db.get(ProjectMember, (project.id, user.id)) is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, t("Only the people of the project can ask for it"))
    if project.retired_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, t("The project {slug} is retired", slug=project.slug))
    base = await service.current_setup(db, project.id)
    if base is not None:
        form = service.form_of(base)
    else:  # a project made by hand: its own answers, and no dataset yet
        form = RequestForm.model_validate(
            {
                "project": {
                    "slug": project.slug,
                    "name": project.name,
                    "team": project.team,
                    "description": project.description,
                    "criticality": project.criticality,
                    "classification": project.classification,
                    "contacts": project.contacts or [],
                    "directory_groups": project.directory_groups or [],
                }
            }
        )
    form.access.new_keys = False
    form.notes = None
    if body.kind == "retire":
        form.retire = body.retire or RetireInfo()
        title = body.title or t("Retire {project}", project=project.slug)
    else:
        form.retire = None
        title = body.title or t("Change to {project}", project=project.slug)
    now = datetime.now(UTC)
    req = OnboardingRequest(
        number=await service.next_number(db, now),
        kind=body.kind,
        base_request_id=base.id if base else None,
        title=title[:200],
        requested_by=user.id,
        project_id=project.id,
        form=form.model_dump(mode="json"),
        overrides=dict(base.overrides or {}) if base else {},  # the DBA team's earlier choices stay
        target_cluster_id=base.target_cluster_id if base else None,
        status="draft",
        updated_at=now,
    )
    db.add(req)
    await db.flush()
    record(
        db,
        f"request.create_{body.kind}",
        user=user,
        target_type="request",
        target_id=req.id,
        details={"number": req.number, "project": project.slug, "base": base.number if base else None},
        ip=client_ip(request),
    )
    await db.commit()
    return await _request_out(db, req, user)


@router.get("/requests/{request_id}")
async def get_request(request_id: int, db: DbSession, user: AnyUser) -> RequestOut:
    return await _request_out(db, await _load(db, user, request_id), user)


@router.put("/requests/{request_id}")
async def update_request(request_id: int, body: RequestIn, db: DbSession, user: AnyUser) -> RequestOut:
    req = await _load(db, user, request_id)
    if req.status not in service.EDITABLE:
        raise HTTPException(
            status.HTTP_409_CONFLICT, t("Only drafts and requests sent back for changes can be edited")
        )
    if req.requested_by != user.id and not _is_admin(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, t("Only the person who asked can change the request"))
    req.title = body.title
    req.form = body.form.model_dump(mode="json")
    req.updated_at = datetime.now(UTC)
    await db.commit()
    return await _request_out(db, req, user)


@router.post("/requests/{request_id}/transition")
async def transition(
    request_id: int, body: TransitionIn, request: Request, db: DbSession, user: AnyUser
) -> RequestOut:
    req = await _load(db, user, request_id)
    starts, admin_only, needs_comment, to = TRANSITIONS[body.action]
    admin = _is_admin(user)
    if admin_only and not admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, t("Only the DBA team can do this"))
    if not admin_only and not admin and req.requested_by != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, t("Only the person who asked can do this"))
    if req.status not in starts:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            t(
                "This request is {status}: it cannot do that now",
                status=t(STATUS_WORDS.get(req.status, req.status)),
            ),
        )
    if needs_comment and not (body.comment or "").strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, t("Say why, so the team knows what to do"))
    if body.action == "submit":
        form = service.form_of(req)
        found = await service.problems(db, req, form, user, admin)
        if found:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Not complete yet: " + "; ".join(found[:5])
            )
        req.submitted_at = datetime.now(UTC)
    if body.action in ("reject",):
        req.decided_at, req.decided_by = datetime.now(UTC), user.username
    service.move(db, req, user, to, body.comment)
    record(
        db,
        f"request.{body.action}",
        user=user,
        target_type="request",
        target_id=req.id,
        details={"number": req.number},
        ip=client_ip(request),
    )
    await db.commit()
    return await _request_out(db, req, user)


@router.post("/requests/{request_id}/comments")
async def add_comment(request_id: int, body: CommentIn, db: DbSession, user: AnyUser) -> RequestOut:
    req = await _load(db, user, request_id)  # the team (the requester and project members) and admins
    if sees_everything(user) and not _is_admin(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, t("Viewers can read requests but not comment"))
    service.activity(db, req, user, kind="comment", body=body.body.strip())
    req.updated_at = datetime.now(UTC)
    await db.commit()
    return await _request_out(db, req, user)


# ------------------------------------------------------------------ recommendation and approval
def _recommendation_out(rec: service.Recommendation, admin: bool) -> RecommendationOut:
    facts = rec.facts
    return RecommendationOut(
        cluster_id=facts.id or None,
        cluster=facts.name,
        version=".".join(str(v) for v in facts.version),
        license=facts.license,
        synthetic_source=facts.synthetic_source,
        disk_gb=round(sum(s.sizing.disk_gb for s in rec.setups), 1),
        shards=sum(s.sizing.shards for s in rec.setups),
        setups=[SetupOut.model_validate(asdict(s)) for s in rec.setups],
        fits=[FitOut.model_validate(asdict(f)) for f in rec.fits] if admin else [],
    )


@router.post("/requests/{request_id}/recommendation")
async def recommendation(
    request_id: int, body: RecommendationIn, db: DbSession, user: AnyUser, settings: AppSettings
) -> RecommendationOut:
    """The recommended setup on the target (or best-fitting) cluster. Admins may try a cluster and overrides
    without saving them."""
    req = await _load(db, user, request_id)
    admin = _is_admin(user)
    if admin and body.overrides is not None:
        req.overrides = body.overrides.model_dump(mode="json")  # for this answer only: not committed
    rec = await service.recommendation(db, req, settings, body.cluster_id if admin else None)
    await db.rollback()
    return _recommendation_out(rec, admin)


@router.post("/requests/{request_id}/approve")
async def approve(
    request_id: int, body: ApproveIn, request: Request, db: DbSession, admin: AdminUser, settings: AppSettings
) -> RequestOut:
    """Approve on one cluster with the DBA's choices: makes the project (if new) and the provisioning plan.
    Approving again (before it is set up) makes a new plan with the new choices."""
    req = await _load(db, admin, request_id)
    if req.status not in APPROVABLE:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            t(
                "This request is {status}: it cannot do that now",
                status=t(STATUS_WORDS.get(req.status, req.status)),
            ),
        )
    cluster = await db.get(Cluster, body.target_cluster_id)
    if cluster is None or not cluster.enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("No such cluster"))
    form = service.form_of(req)
    found = service.missing_for_approval(form, req.kind)
    if found:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Not complete: " + "; ".join(found[:5]))
    req.target_cluster_id = cluster.id
    req.overrides = body.overrides.model_dump(mode="json")
    requester = await db.get(User, req.requested_by) if req.requested_by else None
    warnings: list[str] = []
    if req.kind == "retire":
        project = await service.ensure_project(db, req, form, requester)
        roles, mappings = await _project_access(db, project.slug, cluster.id)
        steps = plan.retire_steps(project.slug, roles, mappings)
    else:
        rec = await service.recommendation(db, req, settings, cluster.id)
        if rec.facts.id != cluster.id:
            raise HTTPException(status.HTTP_409_CONFLICT, t("The portal has not collected this cluster yet"))
        project = await service.ensure_project(db, req, form, requester)
        dns, warnings = await service.group_dns(db, settings, service.wanted_groups(form))
        base = await db.get(OnboardingRequest, req.base_request_id) if req.base_request_id else None
        existing = (
            frozenset(d.name for d in service.form_of(base).datasets)
            if base is not None and req.kind == "change"
            else frozenset()
        )
        steps = plan.build_steps(form, rec.setups, body.overrides, req.number, dns, existing=existing)
    row = ProvisioningPlan(
        request_id=req.id, cluster_id=cluster.id, steps=[s.as_dict() for s in steps], warnings=warnings
    )
    db.add(row)
    req.decided_at, req.decided_by = datetime.now(UTC), admin.username
    if req.status != "approved":
        service.move(db, req, admin, "approved", body.comment)
    elif body.comment:
        service.activity(db, req, admin, kind="comment", body=body.comment)
    record(
        db,
        "request.approve",
        user=admin,
        target_type="request",
        target_id=req.id,
        details={"number": req.number, "cluster": cluster.name, "project": project.slug},
        ip=client_ip(request),
    )
    await db.commit()
    return await _request_out(db, req, admin)


async def _project_access(db: AsyncSession, project: str, cluster_id: int) -> tuple[list[str], list[str]]:
    """The roles and role mappings ES Manager made for a project on a cluster: the ones it sets up, and any
    other it finds there marked as the project's."""
    roles = {f"{project}-writer", f"{project}-reader"}
    mappings = {f"{project}-readers"}
    for row in await db.scalars(
        select(EsObject).where(
            EsObject.cluster_id == cluster_id,
            EsObject.kind.in_(("role", "role_mapping")),
            EsObject.deleted_at.is_(None),
        )
    ):
        meta = (row.body or {}).get("metadata") or {}
        if meta.get("managed_by") == "esm" and meta.get("project") == project:
            (roles if row.kind == "role" else mappings).add(row.name)
    return sorted(roles), sorted(mappings)


# ------------------------------------------------------------------ provisioning
@router.post("/requests/{request_id}/plan/dry-run")
async def dry_run(request_id: int, db: DbSession, admin: AdminUser, settings: AppSettings) -> PlanOut:
    """Compare every step with the cluster, using the portal's own read-only account."""
    req = await _load(db, admin, request_id)
    row = await _plan_or_404(db, req)
    overrides = service.overrides_of(req)
    cluster, es = await _portal_client(db, settings, row.cluster_id)
    try:
        async with es:
            row.dry_run = await provision.dry_run(
                es, _steps(row), service.form_of(req).project.slug, req.number, overrides.template_priority
            )
    except (ESError, ESUnavailable) as exc:
        raise _es_failure(exc, t("The portal's account")) from exc
    await db.commit()
    return _plan_out(row, cluster.name)


@router.post("/requests/{request_id}/plan/apply")
async def apply_plan(
    request_id: int, body: AccountIn, request: Request, db: DbSession, admin: AdminUser, settings: AppSettings
) -> ApplyOut:
    """Apply the plan with an account that may manage templates, ILM, pipelines and security. The account is
    used for this call only; new API keys are returned once and never stored."""
    req = await _load(db, admin, request_id)
    if req.status not in ("approved", "provisioning"):
        raise HTTPException(status.HTTP_409_CONFLICT, t("Only an approved request can be set up"))
    row = await _plan_or_404(db, req)
    steps = _steps(row)
    project = service.form_of(req).project.slug
    priority = service.overrides_of(req).template_priority
    cluster, es = await _portal_client(db, settings, row.cluster_id)
    try:
        async with es:
            row.dry_run = await provision.dry_run(es, steps, project, req.number, priority)
    except (ESError, ESUnavailable) as exc:
        raise _es_failure(exc, t("The portal's account")) from exc
    checks = row.dry_run["steps"]
    if row.dry_run["conflicts"]:
        await db.commit()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            t(
                "The dry run found conflicts: {conflicts}",
                conflicts="; ".join(
                    i18n.render(c["reason"]) or "" for c in checks.values() if c["action"] == "conflict"
                ),
            ),
        )
    elevated = connection(cluster.hosts, cluster.tls_mode, cluster.ca_pem, body.model_dump())
    try:
        async with ESClient(elevated, ca_bundle=settings.ca_bundle) as admin_es:
            lacking = await provision.missing_privileges(admin_es, steps, checks)
            if lacking:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    t(
                        "The account {user} may not: {privileges}",
                        user=body.username,
                        privileges="; ".join(lacking[:8]),
                    ),
                )
            results, keys = await provision.apply(admin_es, steps, checks)
    except (ESError, ESUnavailable) as exc:
        raise _es_failure(exc, t("The account {user}", user=body.username)) from exc
    row.results = results
    row.attempts += 1
    row.applied_at, row.applied_by = datetime.now(UTC), admin.username
    failed = any(r["status"] == "failed" for r in results)
    row.status = "failed" if failed else "applied"
    if req.status == "approved":
        service.move(db, req, admin, "provisioning")
    if not failed:
        _, es = await _portal_client(db, settings, row.cluster_id)
        try:
            async with es:
                await service.record_verification(db, req, row, await provision.verify(es, steps, req.number))
        except (ESError, ESUnavailable):
            pass  # Check the cluster tries again (and, with automatic collection, the worker)
    record(
        db,
        "request.apply",
        user=admin,
        target_type="request",
        target_id=req.id,
        details={
            "number": req.number,
            "cluster": cluster.name,
            "account": body.username,
            "steps": {r["key"]: r["status"] for r in results},
            "api_keys": [{"name": k["name"], "id": k["id"]} for k in keys],
        },
        ip=client_ip(request),
    )
    await db.commit()
    return ApplyOut(plan=_plan_out(row, cluster.name), keys=[NewKey.model_validate(k) for k in keys])


@router.post("/requests/{request_id}/plan/script")
async def export_script(
    request_id: int, body: ScriptIn, request: Request, db: DbSession, admin: AdminUser
) -> ScriptOut:
    """The plan as a Kibana Dev Tools or curl script, for a DBA to run; the portal then checks the cluster."""
    req = await _load(db, admin, request_id)
    if req.status not in ("approved", "provisioning", "active"):
        raise HTTPException(status.HTTP_409_CONFLICT, t("Only an approved request has a script"))
    row = await _plan_or_404(db, req)
    cluster = await db.get(Cluster, row.cluster_id)
    header = [
        f"ES Manager {req.number}: {req.title}",
        f"Project {service.form_of(req).project.slug}, cluster {cluster.name if cluster else row.cluster_id}",
        f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC"
        + (" from the dry run of " + str((row.dry_run or {}).get("ran_at", ""))[:16] if row.dry_run else ""),
    ]
    checks = (row.dry_run or {}).get("steps") or {}
    steps = _steps(row)
    if body.format == "curl":
        content = plan.curl_script(steps, checks, header)
        filename = f"{req.number}.sh"
    else:
        content = plan.devtools_script(steps, checks, header)
        filename = f"{req.number}-devtools.txt"
    if row.status == "planned":
        row.status = "exported"
    if req.status == "approved":
        service.move(db, req, admin, "provisioning", f"Script exported ({body.format}).")
    record(
        db,
        "request.export_script",
        user=admin,
        target_type="request",
        target_id=req.id,
        details={"number": req.number, "format": body.format},
        ip=client_ip(request),
    )
    await db.commit()
    return ScriptOut(filename=filename, content=content)


@router.post("/requests/{request_id}/plan/verify")
async def verify_plan(request_id: int, db: DbSession, admin: AdminUser, settings: AppSettings) -> PlanOut:
    """Check the cluster now, with the portal's read-only account."""
    req = await _load(db, admin, request_id)
    row = await _plan_or_404(db, req)
    cluster, es = await _portal_client(db, settings, row.cluster_id)
    try:
        async with es:
            await service.record_verification(
                db, req, row, await provision.verify(es, _steps(row), req.number)
            )
    except (ESError, ESUnavailable) as exc:
        raise _es_failure(exc, t("The portal's account")) from exc
    await db.commit()
    return _plan_out(row, cluster.name)


@router.get("/requests/{request_id}/guide")
async def usage_guide(
    request_id: int, db: DbSession, user: AnyUser, settings: AppSettings
) -> list[GuideSection]:
    req = await _load(db, user, request_id)
    if req.kind == "retire":
        raise HTTPException(status.HTTP_409_CONFLICT, t("A retire request has no guide"))
    if req.status not in ("approved", "provisioning", "active"):
        raise HTTPException(status.HTTP_409_CONFLICT, t("The guide comes with the approval"))
    row = await _plan_or_404(db, req)
    cluster = await db.get(Cluster, row.cluster_id)
    rec = await service.recommendation(db, req, settings, row.cluster_id)
    steps = _steps(row)
    mapping = next((s for s in steps if s.kind == "role_mapping"), None)
    groups = (
        [
            rule["field"]["groups"]
            for rule in ((mapping.body or {}).get("rules") or {}).get("any", [])
            if "groups" in rule.get("field", {})
        ]
        if mapping
        else []
    )
    sections = guide.build(
        service.form_of(req),
        rec.setups,
        number=req.number,
        cluster=cluster.name if cluster else "?",
        url=cluster.hosts[0] if cluster and cluster.hosts else None,
        keys=[s.name for s in steps if s.kind == "api_key"] or _kept_keys(req),
        groups=groups,
    )
    return [GuideSection.model_validate(asdict(s)) for s in sections]


def _kept_keys(req: OnboardingRequest) -> list[str]:
    """A change request without new keys: the keys the team already has."""
    if req.kind != "change":
        return []
    form = service.form_of(req)
    slug = form.project.slug
    return [f"{slug}-writer"] * form.access.writer_key + [f"{slug}-reader"] * form.access.reader_key


@router.post("/onboarding/infer")
async def infer_fields(body: InferIn, _: RequesterUser) -> InferOut:
    """Fields (types and uses) guessed from one sample document, for the team to correct."""
    try:
        sample = json.loads(body.sample)
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, t("Not valid JSON: {exc}", exc=exc)
        ) from exc
    if not isinstance(sample, dict):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, t("Paste one document: a JSON object"))
    return InferOut(fields=infer(sample, body.use_case), avg_doc_bytes=sample_size(sample))
