"""Runs every rule on every cluster and keeps the findings in step: new ones open, gone ones resolve,
returning ones reopen. A cluster that cannot be collected keeps its findings (nothing is known about it)."""

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import esm.advisor.rules  # noqa: F401 - registers the rules
from esm.advisor.facts import FleetFacts, load_cluster
from esm.advisor.rule import (
    RULES,
    SEVERITIES,
    Finding,
    RuleConfig,
    configs,
    run_cluster_rules,
    run_fleet_rules,
)
from esm.db.models import AdvisorFinding, AppSetting, Cluster
from esm.i18n import Text, to_json
from esm.telemetry.config import load_setting, save_setting

log = structlog.get_logger("esm.advisor")

SETTING = "advisor"  # {"rules": {key: {"enabled", "off_in", "values"}}}
STATUS = "advisor_status"  # the last run: when, how long, errors
OPEN, ACKNOWLEDGED, SUPPRESSED, RESOLVED = "open", "acknowledged", "suppressed", "resolved"
ACTIVE = (OPEN, ACKNOWLEDGED)
# While a cluster cannot be collected only this rule runs for it; its other findings stay as they were.
COLLECTION_RULE = "collection.failing"


def fingerprint(finding: Finding) -> str:
    parts = (finding.rule, str(finding.cluster_id or ""), finding.object_kind, finding.object_key)
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def rank(severity: str) -> int:
    return SEVERITIES.index(severity) if severity in SEVERITIES else 0


@dataclass
class RunResult:
    seen: int = 0
    opened: list[int] = field(
        default_factory=list
    )  # new or back again, or more severe: worth telling someone
    resolved: int = 0
    errors: list[str] = field(default_factory=list)


def english(text: Text, *, code: bool = False) -> str:
    return text if isinstance(text, str) else text.render("en", isolate=not code)


async def rule_configs(db: AsyncSession) -> dict[str, RuleConfig]:
    return configs(await load_setting(db, SETTING))


def _update(row: AdvisorFinding, finding: Finding, now: datetime) -> None:
    row.category = RULES[finding.rule].category
    row.family_key = finding.family_key
    row.project_id = finding.project_id
    row.severity = finding.severity
    # English in the columns (search, notifications in English); the messages render for each reader.
    row.title = english(finding.title)[:500]
    row.detail = english(finding.detail)
    row.evidence = finding.evidence
    row.fix = english(finding.fix, code=True) if finding.fix else None
    row.fix_note = english(finding.fix_note) if finding.fix_note else None
    row.texts = {
        "title": to_json(finding.title),
        "detail": to_json(finding.detail),
        "fix": to_json(finding.fix),
        "fix_note": to_json(finding.fix_note),
    }
    row.last_seen_at = now


async def reconcile(
    db: AsyncSession,
    findings: list[Finding],
    *,
    now: datetime,
    judged: set[tuple[int | None, str]],
) -> RunResult:
    """Store what the rules see. judged: (cluster id, rule) pairs whose absence means "resolved"."""
    result = RunResult(seen=len(findings))
    current = {fingerprint(f): f for f in findings}
    rows = {
        row.fingerprint: row
        for row in await db.scalars(
            select(AdvisorFinding).where(
                or_(AdvisorFinding.status != RESOLVED, AdvisorFinding.fingerprint.in_(list(current)))
            )
        )
    }
    for fp, finding in current.items():
        row = rows.get(fp)
        if row is None:
            row = AdvisorFinding(
                fingerprint=fp,
                rule=finding.rule,
                cluster_id=finding.cluster_id,
                object_kind=finding.object_kind,
                object_key=finding.object_key[:400],
                status=OPEN,
                first_seen_at=now,
            )
            _update(row, finding, now)
            db.add(row)
            await db.flush()
            result.opened.append(row.id)
            continue
        worse = rank(finding.severity) > rank(row.severity)
        _update(row, finding, now)
        if row.status == RESOLVED:
            row.status, row.resolved_at, row.reopened = OPEN, None, row.reopened + 1
            row.status_by = row.status_at = row.status_note = row.suppressed_until = None
            row.notified_at = None  # back again: worth telling
            result.opened.append(row.id)
        elif row.status == SUPPRESSED and row.suppressed_until and row.suppressed_until <= now:
            row.status, row.suppressed_until = OPEN, None
            result.opened.append(row.id)
        elif worse and row.status != SUPPRESSED:
            row.notified_at = None  # more severe than when told
            result.opened.append(row.id)
    for fp, row in rows.items():
        if fp in current or row.status == RESOLVED:
            continue
        if (row.cluster_id, row.rule) in judged or (None, row.rule) in judged:
            row.status, row.resolved_at = RESOLVED, now
            result.resolved += 1
    return result


async def run_advisor(sessionmaker: async_sessionmaker[AsyncSession]) -> RunResult:
    """One pass over every cluster and the fleet; returns what changed."""
    started = datetime.now(UTC)
    findings: list[Finding] = []
    judged: set[tuple[int | None, str]] = set()
    errors: list[str] = []
    async with sessionmaker() as db:
        rule_settings = await rule_configs(db)
        clusters = list(await db.scalars(select(Cluster).where(Cluster.enabled.is_(True))))
        for cluster in clusters:
            if cluster.status == "pending":
                continue  # never collected: nothing to judge yet
            facts = await load_cluster(db, cluster, started)
            reachable = cluster.status == "ok"
            if reachable:
                found, failed = run_cluster_rules(facts, rule_settings)
            else:
                only = {COLLECTION_RULE: rule_settings.get(COLLECTION_RULE) or RuleConfig()}
                found, failed = run_cluster_rules(facts, only)
            findings.extend(found)
            errors.extend(f"{cluster.slug}: {e}" for e in failed)
            broken = {e.split(":", 1)[0] for e in failed}
            for key, spec in RULES.items():
                if spec.fleet or key in broken or (not reachable and key != COLLECTION_RULE):
                    continue
                judged.add((cluster.id, key))
        fleet_found, fleet_failed = run_fleet_rules(FleetFacts(clusters, started), rule_settings)
        findings.extend(fleet_found)
        errors.extend(fleet_failed)
        broken = {e.split(":", 1)[0] for e in fleet_failed}
        judged |= {(None, key) for key, spec in RULES.items() if spec.fleet and key not in broken}
        result = await reconcile(db, findings, now=started, judged=judged)
        result.errors = errors
        await save_setting(
            db,
            STATUS,
            {
                "at": started.isoformat(),
                "seconds": round((datetime.now(UTC) - started).total_seconds(), 2),
                "findings": len(findings),
                "opened": len(result.opened),
                "resolved": result.resolved,
                "errors": errors[:20],
            },
        )
        await db.commit()
    if errors:
        log.warning("advisor.rule_errors", errors=errors[:5])
    log.info("advisor.run", findings=len(findings), opened=len(result.opened), resolved=result.resolved)
    return result


async def set_status(
    db: AsyncSession, row: AdvisorFinding, action: str, *, by: str, note: str | None, until: datetime | None
) -> None:
    now = datetime.now(UTC)
    if action == "reopen":
        row.status, row.suppressed_until = OPEN, None
    elif action == "acknowledge":
        row.status, row.suppressed_until = ACKNOWLEDGED, None
    elif action == "suppress":
        row.status, row.suppressed_until = SUPPRESSED, until
    else:
        raise ValueError(action)
    row.status_by, row.status_at, row.status_note = by, now, note


async def last_run(db: AsyncSession) -> dict[str, Any] | None:
    row = await db.get(AppSetting, STATUS)
    return row.value if row else None
