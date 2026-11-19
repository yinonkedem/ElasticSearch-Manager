"""Automations (admins): templates of Elasticsearch requests with fields; a dry run with the portal's account,
then an apply with an admin account typed for the run (never stored), or a Kibana Dev Tools script."""

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from esm import automations, guides, i18n
from esm.api.deps import AdminUser, AppSettings, DbSession, client_ip
from esm.automations import AutomationError, AutomationField, AutomationSpec, AutomationStep
from esm.clusters import cluster_connection, connection, secret_box
from esm.crypto import MasterKeyMissing
from esm.db.models import Automation, AutomationRun, Cluster, EsObject
from esm.es.client import ESClient, ESError, ESUnavailable
from esm.i18n import t
from esm.portal_audit import record

router = APIRouter(prefix="/api/automations", tags=["automations"])


class AutomationSummary(BaseModel):
    slug: str
    name: str
    description: str | None
    builtin: bool
    steps: int
    last_run_at: datetime | None
    last_run_by: str | None


class AutomationOut(AutomationSpec):
    slug: str
    builtin: bool
    updated_at: datetime | None = None
    updated_by: str | None = None


class AutomationRunIn(BaseModel):
    cluster_id: int
    values: dict[str, Any] = Field(default_factory=dict)


class AutomationAccount(BaseModel):
    username: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=1, max_length=1024)


class AutomationApplyIn(AutomationRunIn):
    account: AutomationAccount


class AutomationStepOut(BaseModel):
    number: int
    title: str
    method: str
    path: str
    body: Any
    action: str | None = None  # create | update | unchanged | read | run | unknown
    changed: list[str] = Field(default_factory=list)
    current: Any = None
    reason: str | None = None
    response: Any = None
    result: str | None = None  # done | skipped | failed
    result_detail: str | None = None


class AutomationCheck(BaseModel):
    steps: list[AutomationStepOut]


class AutomationKey(BaseModel):
    name: str | None
    id: str | None
    encoded: str
    expiration: int | None = None


class AutomationApplyOut(BaseModel):
    run_id: int
    status: str
    steps: list[AutomationStepOut]
    keys: list[AutomationKey]  # API keys the run made: shown once, never kept


class AutomationScript(BaseModel):
    filename: str
    content: str


class AutomationRunOut(BaseModel):
    id: int
    automation: str
    automation_name: str
    cluster_id: int | None
    cluster_name: str
    values: dict[str, Any]
    status: str
    account: str | None
    run_by: str | None
    run_at: datetime
    steps: list[AutomationStepOut]


async def _load(db: AsyncSession, slug: str) -> tuple[AutomationSpec, bool, Automation | None]:
    if slug in automations.BUILTIN:
        return automations.BUILTIN[slug], True, None
    row = await db.scalar(select(Automation).where(Automation.slug == slug))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Automation not found"))
    spec = AutomationSpec(
        name=row.name,
        description=row.description,
        fields=[AutomationField.model_validate(f) for f in row.fields],
        steps=[AutomationStep.model_validate(s) for s in row.steps],
    )
    return spec, False, row


def _out(slug: str, spec: AutomationSpec, builtin: bool, row: Automation | None) -> AutomationOut:
    shown = automations.shown(spec, builtin)
    return AutomationOut(
        **shown.model_dump(),
        slug=slug,
        builtin=builtin,
        updated_at=row.updated_at if row else None,
        updated_by=row.updated_by if row else None,
    )


def _checked(spec: AutomationSpec) -> None:
    problems = automations.spec_problems(spec)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "; ".join(problems))


async def _unique_slug(db: AsyncSession, name: str) -> str:
    base = guides.slugify(name, "automation")
    slug, n = base, 1
    while slug in automations.BUILTIN or await db.scalar(
        select(Automation.id).where(Automation.slug == slug)
    ):
        n += 1
        slug = f"{base[:110]}-{n}"
    return slug


async def _cluster(db: AsyncSession, cluster_id: int) -> Cluster:
    cluster = await db.get(Cluster, cluster_id)
    if cluster is None or not cluster.enabled:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("No such cluster"))
    return cluster


def _portal_es(cluster: Cluster, settings: AppSettings) -> ESClient:
    try:
        return ESClient(cluster_connection(cluster, secret_box(settings)), ca_bundle=settings.ca_bundle)
    except MasterKeyMissing as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


def _failure(exc: Exception, who: str) -> HTTPException:
    if isinstance(exc, ESError):
        if exc.status == 401:
            return HTTPException(status.HTTP_400_BAD_REQUEST, t("Elasticsearch rejected {who}.", who=who))
        return HTTPException(status.HTTP_502_BAD_GATEWAY, f"{exc.error_type}: {exc.reason}")
    return HTTPException(status.HTTP_502_BAD_GATEWAY, t("The cluster did not answer: {exc}", exc=exc))


def _steps(
    requests: list[automations.Request],
    checks: list[dict[str, Any]],
    results: list[dict[str, Any]] | None = None,
) -> list[AutomationStepOut]:
    by_check = {c["number"]: c for c in checks}
    by_result = {r["number"]: r for r in results or []}
    out = []
    for r in requests:
        check, result = by_check.get(r.number, {}), by_result.get(r.number, {})
        out.append(
            AutomationStepOut(
                number=r.number,
                title=r.title,
                method=r.method,
                path=r.path,
                body=r.body,
                action=check.get("action"),
                changed=check.get("changed") or [],
                current=check.get("current"),
                reason=check.get("reason"),
                response=result.get("response") if result else check.get("response"),
                result=result.get("status"),
                result_detail=result.get("detail"),
            )
        )
    return out


@router.get("")
async def list_automations(db: DbSession, _: AdminUser) -> list[AutomationSummary]:
    last: dict[str, AutomationRun] = {}
    for recent in await db.scalars(select(AutomationRun).order_by(AutomationRun.run_at.desc()).limit(500)):
        last.setdefault(recent.automation, recent)
    out = []
    for slug, spec in automations.BUILTIN.items():
        shown = automations.shown(spec, True)
        run = last.get(slug)
        out.append(
            AutomationSummary(
                slug=slug,
                name=shown.name,
                description=shown.description,
                builtin=True,
                steps=len(spec.steps),
                last_run_at=run.run_at if run else None,
                last_run_by=run.run_by if run else None,
            )
        )
    for row in await db.scalars(select(Automation).order_by(Automation.name)):
        run = last.get(row.slug)
        out.append(
            AutomationSummary(
                slug=row.slug,
                name=row.name,
                description=row.description,
                builtin=False,
                steps=len(row.steps),
                last_run_at=run.run_at if run else None,
                last_run_by=run.run_by if run else None,
            )
        )
    return out


@router.get("/runs")
async def runs(
    db: DbSession,
    _: AdminUser,
    automation: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=500),
) -> list[AutomationRunOut]:
    query = select(AutomationRun).order_by(AutomationRun.run_at.desc()).limit(limit)
    if automation:
        query = query.where(AutomationRun.automation == automation)
    out = []
    for run in await db.scalars(query):
        requests = [automations.Request.from_dict(step) for step in run.steps]
        out.append(
            AutomationRunOut(
                id=run.id,
                automation=run.automation,
                automation_name=run.automation_name,
                cluster_id=run.cluster_id,
                cluster_name=run.cluster_name,
                values=run.values,
                status=run.status,
                account=run.account,
                run_by=run.run_by,
                run_at=run.run_at,
                steps=_steps(requests, run.dry_run or [], run.results),
            )
        )
    return out


@router.get("/roles")
async def cluster_roles(db: DbSession, _: AdminUser, cluster_id: int) -> list[str]:
    """The roles of a cluster, as collected (for fields that copy a role)."""
    rows = await db.scalars(
        select(EsObject.name)
        .where(EsObject.cluster_id == cluster_id, EsObject.kind == "role", EsObject.deleted_at.is_(None))
        .order_by(EsObject.name)
    )
    return list(rows)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_automation(
    body: AutomationSpec, request: Request, db: DbSession, admin: AdminUser
) -> AutomationOut:
    _checked(body)
    now = datetime.now(UTC)
    row = Automation(
        slug=await _unique_slug(db, body.name),
        name=body.name,
        description=body.description,
        fields=[f.model_dump() for f in body.fields],
        steps=[s.model_dump() for s in body.steps],
        created_by=admin.username,
        updated_at=now,
        updated_by=admin.username,
    )
    db.add(row)
    await db.flush()
    record(
        db,
        "automation.create",
        user=admin,
        target_type="automation",
        target_id=row.id,
        details={"slug": row.slug},
        ip=client_ip(request),
    )
    await db.commit()
    return _out(row.slug, body, False, row)


@router.get("/{slug}")
async def get_automation(slug: str, db: DbSession, _: AdminUser) -> AutomationOut:
    spec, builtin, row = await _load(db, slug)
    return _out(slug, spec, builtin, row)


@router.put("/{slug}")
async def update_automation(
    slug: str, body: AutomationSpec, request: Request, db: DbSession, admin: AdminUser
) -> AutomationOut:
    _, builtin, row = await _load(db, slug)
    if builtin or row is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, t("A built-in automation cannot be changed: copy it first")
        )
    _checked(body)
    row.name, row.description = body.name, body.description
    row.fields = [f.model_dump() for f in body.fields]
    row.steps = [s.model_dump() for s in body.steps]
    row.updated_at, row.updated_by = datetime.now(UTC), admin.username
    record(
        db,
        "automation.update",
        user=admin,
        target_type="automation",
        target_id=row.id,
        details={"slug": slug},
        ip=client_ip(request),
    )
    await db.commit()
    return _out(slug, body, False, row)


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_automation(slug: str, request: Request, db: DbSession, admin: AdminUser) -> None:
    _, builtin, row = await _load(db, slug)
    if builtin or row is None:
        raise HTTPException(status.HTTP_409_CONFLICT, t("A built-in automation cannot be deleted"))
    record(
        db,
        "automation.delete",
        user=admin,
        target_type="automation",
        target_id=row.id,
        details={"slug": slug, "name": row.name},
        ip=client_ip(request),
    )
    await db.delete(row)
    await db.commit()


@router.post("/{slug}/copy", status_code=status.HTTP_201_CREATED)
async def copy_automation(slug: str, request: Request, db: DbSession, admin: AdminUser) -> AutomationOut:
    """A copy to change: of a built-in automation (in the reader's language) or of a saved one."""
    spec, builtin, _ = await _load(db, slug)
    spec = automations.shown(spec, builtin)
    copy = spec.model_copy(update={"name": t("{name} (copy)", name=spec.name)[:200]})
    return await create_automation(copy, request, db, admin)


async def _prepare(
    db: AsyncSession, slug: str, body: AutomationRunIn, settings: AppSettings, *, script: bool = False
) -> tuple[AutomationSpec, bool, Cluster, dict[str, Any], ESClient]:
    spec, builtin, _ = await _load(db, slug)
    cluster = await _cluster(db, body.cluster_id)
    values, problems = automations.parse_values(spec, body.values)
    if script:  # a script leaves <field> where a secret goes: nothing to type for it
        secret = {f.key for f in spec.fields if f.kind == "secret"}
        problems = {key: problem for key, problem in problems.items() if key not in secret}
        values = {**values, **{key: f"<{key}>" for key in secret}}
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"fields": problems})
    return spec, builtin, cluster, values, _portal_es(cluster, settings)


@router.post("/{slug}/check")
async def check(
    slug: str, body: AutomationRunIn, db: DbSession, _: AdminUser, settings: AppSettings
) -> AutomationCheck:
    """The requests with the values in them, and what each would do on the cluster (the portal's account)."""
    spec, builtin, _cluster_row, values, es = await _prepare(db, slug, body, settings)
    try:
        async with es:
            requests = await automations.requests_of(spec, values, slug=slug, builtin=builtin, es=es)
            checks = await automations.dry_run(es, requests)
    except AutomationError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except (ESError, ESUnavailable) as exc:
        raise _failure(exc, t("The portal's account")) from exc
    secrets = automations.secret_values(spec, values)
    return AutomationCheck(
        steps=_steps(automations.hidden(requests, secrets), automations.hide(checks, secrets))
    )


@router.post("/{slug}/apply")
async def apply(
    slug: str,
    body: AutomationApplyIn,
    request: Request,
    db: DbSession,
    admin: AdminUser,
    settings: AppSettings,
) -> AutomationApplyOut:
    """A fresh dry run with the portal's account, then the requests with the admin account typed for this run
    (used for this call only, never stored). API keys a request makes are returned once and never kept."""
    spec, builtin, cluster, values, es = await _prepare(db, slug, body, settings)
    try:
        async with es:
            requests = await automations.requests_of(spec, values, slug=slug, builtin=builtin, es=es)
            checks = await automations.dry_run(es, requests)
    except AutomationError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except (ESError, ESUnavailable) as exc:
        raise _failure(exc, t("The portal's account")) from exc
    elevated = connection(cluster.hosts, cluster.tls_mode, cluster.ca_pem, body.account.model_dump())
    try:
        async with ESClient(elevated, ca_bundle=settings.ca_bundle) as admin_es:
            await admin_es.get("/_security/_authenticate")  # a wrong password stops here, before any change
            results, keys = await automations.apply(admin_es, requests, checks)
    except (ESError, ESUnavailable) as exc:
        raise _failure(exc, t("The account {user}", user=body.account.username)) from exc
    failed = any(r["status"] == "failed" for r in results)
    name = automations.shown(spec, builtin).name
    # Kept and shown with every secret (a password typed for the run) as ********.
    secrets = automations.secret_values(spec, values)
    shown = automations.hidden(requests, secrets)
    checks, results = automations.hide(checks, secrets), automations.hide(results, secrets)
    run = AutomationRun(
        automation=slug,
        automation_name=name[:200],
        cluster_id=cluster.id,
        cluster_name=cluster.name,
        values=automations.masked_values(spec, values),
        steps=[r.as_dict() for r in shown],
        dry_run=checks,
        results=results,
        status="failed" if failed else "applied",
        account=body.account.username,
        run_by=admin.username,
    )
    db.add(run)
    record(
        db,
        "automation.apply",
        user=admin,
        target_type="automation",
        target_id=slug,
        details={
            "cluster": cluster.name,
            "account": body.account.username,
            "values": automations.masked_values(spec, values),
            "steps": {str(r["number"]): r["status"] for r in results},
            "api_keys": [{"name": k["name"], "id": k["id"]} for k in keys],
        },
        ip=client_ip(request),
    )
    await db.commit()
    return AutomationApplyOut(
        run_id=run.id,
        status=run.status,
        steps=_steps(shown, checks, results),
        keys=[AutomationKey.model_validate(k) for k in keys],
    )


@router.post("/{slug}/script")
async def script(
    slug: str, body: AutomationRunIn, request: Request, db: DbSession, admin: AdminUser, settings: AppSettings
) -> AutomationScript:
    """The requests, values filled in, for Kibana Dev Tools: to run by hand."""
    spec, builtin, cluster, values, es = await _prepare(db, slug, body, settings, script=True)
    try:
        async with es:
            # Scripts keep English comments (built-in titles in English): Kibana and terminals do not lay out
            # Hebrew.
            with i18n.using("en"):
                requests = await automations.requests_of(spec, values, slug=slug, builtin=builtin, es=es)
    except AutomationError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except (ESError, ESUnavailable) as exc:
        raise _failure(exc, t("The portal's account")) from exc
    header = [f"Generated {datetime.now(UTC):%Y-%m-%d %H:%M} UTC by {admin.username}"]
    if secret := [f"<{f.key}>" for f in spec.fields if f.kind == "secret"]:
        header.append(f"Replace {', '.join(secret)} before running: secrets are never written into scripts.")
    content = automations.script(spec.name, cluster.name, requests, header)
    record(
        db,
        "automation.script",
        user=admin,
        target_type="automation",
        target_id=slug,
        details={"cluster": cluster.name, "values": automations.masked_values(spec, values)},
        ip=client_ip(request),
    )
    await db.commit()
    return AutomationScript(filename=f"{slug}-{cluster.slug}.txt", content=content)
