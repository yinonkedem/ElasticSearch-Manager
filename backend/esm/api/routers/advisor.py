"""The advisor: what is wrong where, how to fix it, and admins' acknowledgements and rule settings."""

from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import structlog
from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from esm import i18n
from esm.advisor.engine import ACTIVE, RESOLVED, SETTING, last_run, rule_configs, run_advisor, set_status
from esm.advisor.notify import notify
from esm.advisor.rule import CATEGORIES, RULES
from esm.api.access import can_view_family, can_view_project
from esm.api.deps import AdminUser, AnyUser, AppSettings, DbSession, ViewerUser, client_ip
from esm.db.models import AdvisorFinding, Cluster, EsFamily, Project
from esm.i18n import t
from esm.portal_audit import record
from esm.telemetry.config import load_setting, save_setting

log = structlog.get_logger("esm.advisor")
router = APIRouter(prefix="/api/advisor", tags=["advisor"])

Status = Literal["active", "open", "acknowledged", "suppressed", "resolved", "all"]


class FindingOut(BaseModel):
    id: int
    rule: str
    rule_title: str
    category: str
    cluster_id: int | None
    cluster: str | None
    environment: str | None
    object_kind: str
    object_key: str
    family_key: str | None
    family_id: int | None
    project_id: int | None
    project: str | None
    severity: str
    title: str
    detail: str
    evidence: dict[str, Any]
    fix: str | None
    fix_note: str | None
    status: str
    first_seen_at: datetime
    last_seen_at: datetime
    resolved_at: datetime | None
    reopened: int
    status_by: str | None
    status_at: datetime | None
    status_note: str | None
    suppressed_until: datetime | None


class AdvisorSummary(BaseModel):
    open: dict[str, int]  # severity -> count, open and acknowledged
    categories: dict[str, int]
    suppressed: int
    resolved_week: int
    last_run: dict[str, Any] | None
    # on_demand: the checks run only on Check now; automatic: every 15 minutes as well
    collection: Literal["on_demand", "automatic"] = "on_demand"


class FindingStatusIn(BaseModel):
    action: Literal["acknowledge", "suppress", "reopen"]
    note: str | None = Field(default=None, max_length=1000)
    until: datetime | None = None  # suppress until this time (none: until reopened)


class AdvisorRuleOut(BaseModel):
    key: str
    category: str
    category_title: str
    title: str
    description: str
    defaults: dict[str, Any]
    enabled: bool
    off_in: list[str]
    values: dict[str, Any]
    active: int  # open and acknowledged findings


class AdvisorRuleIn(BaseModel):
    enabled: bool = True
    off_in: list[str] = Field(default_factory=list, max_length=50)
    values: dict[str, Any] = Field(default_factory=dict)


async def _out(db: AsyncSession, rows: list[AdvisorFinding]) -> list[FindingOut]:
    clusters = {c.id: c for c in await db.scalars(select(Cluster))}
    projects = {p.id: p.slug for p in await db.scalars(select(Project))}
    keys = {(r.cluster_id, r.family_key) for r in rows if r.family_key and r.cluster_id}
    family_ids: dict[tuple[int, str], int] = {}
    if keys:
        for fam in await db.scalars(
            select(EsFamily).where(
                EsFamily.cluster_id.in_({k[0] for k in keys}),
                EsFamily.key.in_({k[1] for k in keys if k[1]}),
                EsFamily.deleted_at.is_(None),
            )
        ):
            family_ids[(fam.cluster_id, fam.key)] = fam.id
    out = []
    for r in rows:
        cluster = clusters.get(r.cluster_id) if r.cluster_id else None
        spec = RULES.get(r.rule)
        texts = r.texts or {}
        out.append(
            FindingOut(
                id=r.id,
                rule=r.rule,
                rule_title=t(spec.title) if spec else r.rule,
                category=r.category,
                cluster_id=r.cluster_id,
                cluster=cluster.name if cluster else None,
                environment=cluster.environment.slug if cluster else None,
                object_kind=r.object_kind,
                object_key=r.object_key,
                family_key=r.family_key,
                family_id=family_ids.get((r.cluster_id, r.family_key))
                if r.cluster_id and r.family_key
                else None,
                project_id=r.project_id,
                project=projects.get(r.project_id) if r.project_id else None,
                severity=r.severity,
                # In the reader's language; findings from before 1.1 keep their English until the next check.
                title=i18n.render(texts.get("title"), fallback=r.title) or r.title,
                detail=i18n.render(texts.get("detail"), fallback=r.detail) or r.detail,
                evidence=r.evidence or {},
                fix=i18n.render(texts.get("fix"), fallback=r.fix, isolate=False),
                fix_note=i18n.render(texts.get("fix_note"), fallback=r.fix_note),
                status=r.status,
                first_seen_at=r.first_seen_at,
                last_seen_at=r.last_seen_at,
                resolved_at=r.resolved_at,
                reopened=r.reopened,
                status_by=r.status_by,
                status_at=r.status_at,
                status_note=r.status_note,
                suppressed_until=r.suppressed_until,
            )
        )
    return out


def _by_severity(rows: list[AdvisorFinding]) -> list[AdvisorFinding]:
    order = {"critical": 0, "warning": 1, "info": 2}
    return sorted(rows, key=lambda r: (order.get(r.severity, 3), r.category, r.title))


@router.get("/summary")
async def summary(db: DbSession, _: ViewerUser, settings: AppSettings) -> AdvisorSummary:
    rows = list(await db.scalars(select(AdvisorFinding)))
    active = [r for r in rows if r.status in ACTIVE]
    week = (datetime.now(UTC) - timedelta(days=7)).timestamp()
    return AdvisorSummary(
        open=dict(Counter(r.severity for r in active)),
        categories=dict(Counter(r.category for r in active)),
        suppressed=sum(1 for r in rows if r.status == "suppressed"),
        resolved_week=sum(1 for r in rows if r.resolved_at and r.resolved_at.timestamp() >= week),
        last_run=await last_run(db),
        collection=settings.collection,
    )


@router.get("/findings")
async def findings(
    db: DbSession,
    _: ViewerUser,
    status_filter: Status = Query(default="active", alias="status"),
    severity: Literal["info", "warning", "critical"] | None = None,
    category: str | None = None,
    cluster_id: int | None = None,
    project_id: int | None = None,
    rule: str | None = None,
    q: str | None = Query(default=None, max_length=200),
) -> list[FindingOut]:
    query = select(AdvisorFinding)
    if status_filter == "active":
        query = query.where(AdvisorFinding.status.in_(ACTIVE))
    elif status_filter != "all":
        query = query.where(AdvisorFinding.status == status_filter)
    if severity:
        query = query.where(AdvisorFinding.severity == severity)
    if category:
        query = query.where(AdvisorFinding.category == category)
    if cluster_id is not None:
        query = query.where(AdvisorFinding.cluster_id == cluster_id)
    if project_id is not None:
        query = query.where(AdvisorFinding.project_id == project_id)
    if rule:
        query = query.where(AdvisorFinding.rule == rule)
    if q:
        query = query.where(AdvisorFinding.title.ilike(f"%{q}%"))
    rows = list(await db.scalars(query.order_by(AdvisorFinding.last_seen_at.desc()).limit(2000)))
    return await _out(db, _by_severity(rows))


@router.get("/projects/{project_id}")
async def project_findings(project_id: int, db: DbSession, user: AnyUser) -> list[FindingOut]:
    """A project's findings, for its members too."""
    if await db.get(Project, project_id) is None or not await can_view_project(db, user, project_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Project not found"))
    rows = list(
        await db.scalars(
            select(AdvisorFinding).where(
                AdvisorFinding.project_id == project_id, AdvisorFinding.status.in_(ACTIVE)
            )
        )
    )
    return await _out(db, _by_severity(rows))


@router.get("/families/{family_id}")
async def family_findings(family_id: int, db: DbSession, user: AnyUser) -> list[FindingOut]:
    family = await db.get(EsFamily, family_id)
    if family is None or not await can_view_family(db, user, family):
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Index pattern not found"))
    rows = list(
        await db.scalars(
            select(AdvisorFinding).where(
                AdvisorFinding.cluster_id == family.cluster_id,
                AdvisorFinding.family_key == family.key,
                AdvisorFinding.status.in_(ACTIVE),
            )
        )
    )
    return await _out(db, _by_severity(rows))


@router.post("/findings/{finding_id}/status")
async def change_status(
    finding_id: int, body: FindingStatusIn, request: Request, db: DbSession, admin: AdminUser
) -> FindingOut:
    row = await db.get(AdvisorFinding, finding_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Finding not found"))
    if row.status == RESOLVED:
        raise HTTPException(
            status.HTTP_409_CONFLICT, t("This finding is resolved: the rule no longer sees it")
        )
    await set_status(db, row, body.action, by=admin.username, note=body.note, until=body.until)
    record(
        db,
        f"finding.{body.action}",
        user=admin,
        target_type="finding",
        target_id=row.id,
        details={"rule": row.rule, "title": row.title, "note": body.note, "until": str(body.until or "")},
        ip=client_ip(request),
    )
    await db.commit()
    return (await _out(db, [row]))[0]


@router.get("/rules")
async def rules(db: DbSession, _: ViewerUser) -> list[AdvisorRuleOut]:
    settings = await rule_configs(db)
    active = Counter(
        r.rule for r in await db.scalars(select(AdvisorFinding).where(AdvisorFinding.status.in_(ACTIVE)))
    )
    return [
        AdvisorRuleOut(
            key=key,
            category=spec.category,
            category_title=t(CATEGORIES.get(spec.category, spec.category)),
            title=t(spec.title),
            description=t(spec.description),
            defaults=spec.defaults,
            enabled=settings[key].enabled,
            off_in=settings[key].off_in,
            values=settings[key].values,
            active=active.get(key, 0),
        )
        for key, spec in sorted(RULES.items(), key=lambda item: (item[1].category, item[0]))
    ]


def _checked(key: str, given: dict[str, Any]) -> dict[str, Any]:
    """Values of the same kind as the rule's defaults (numbers stay numbers, lists stay lists)."""
    defaults = RULES[key].defaults
    out: dict[str, Any] = {}
    for name, value in given.items():
        if name not in defaults:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST, t("{key} has no setting {name}", key=key, name=name)
            )
        default = defaults[name]
        if isinstance(default, list):
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST, t("{name} must be a list of names", name=name)
                )
        elif isinstance(default, int | float):
            if not isinstance(value, int | float) or isinstance(value, bool) or value < 0:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST, t("{name} must be a number of 0 or more", name=name)
                )
        out[name] = value
    return out


@router.put("/rules/{key}")
async def update_rule(
    key: str, body: AdvisorRuleIn, request: Request, db: DbSession, admin: AdminUser
) -> AdvisorRuleOut:
    if key not in RULES:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Rule not found"))
    stored = await load_setting(db, SETTING) or {}
    rules_config = dict(stored.get("rules") or {})
    rules_config[key] = {"enabled": body.enabled, "off_in": body.off_in, "values": _checked(key, body.values)}
    await save_setting(db, SETTING, {**stored, "rules": rules_config}, by=admin.username)
    record(
        db,
        "advisor.rule",
        user=admin,
        target_type="rule",
        target_id=key,
        details=rules_config[key],
        ip=client_ip(request),
    )
    await db.commit()
    await run_advisor(request.app.state.sessionmaker)  # the list shows the new settings at once
    return next(r for r in await rules(db, admin) if r.key == key)


@router.post("/run")
async def run_now(request: Request, _: AdminUser, settings: AppSettings) -> dict[str, Any]:
    """Check everything now, then send the notifications (on demand the only way; automatic: also every 15
    minutes)."""
    result = await run_advisor(request.app.state.sessionmaker)
    try:
        told = await notify(request.app.state.sessionmaker, settings)
    except Exception:  # a mail server down must not hide the findings
        log.exception("advisor.notify_failed")
        told = 0
    return {
        "notified": told,
        "findings": result.seen,
        "opened": len(result.opened),
        "resolved": result.resolved,
        "errors": result.errors,
    }
