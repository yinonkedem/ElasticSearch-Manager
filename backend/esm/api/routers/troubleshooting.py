"""The Troubleshooting page: what its topics find on the clusters now (admins: its fixes change clusters)."""

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from esm import troubleshooting
from esm.advisor.rule import RULES
from esm.api.deps import AdminUser, DbSession
from esm.i18n import t

router = APIRouter(prefix="/api/troubleshooting", tags=["troubleshooting"])


class TroubleApply(BaseModel):
    automation: str
    name: str
    values: dict[str, str]


class TroubleServer(BaseModel):
    node: str | None
    host: str | None
    ip: str | None


class TroubleFound(BaseModel):
    rule: str
    rule_title: str
    cluster_id: int
    cluster: str
    environment: str
    severity: str
    title: str
    detail: str
    fix: str | None
    fix_note: str | None
    evidence: dict[str, Any]
    apply: TroubleApply | None
    server: TroubleServer | None
    scan: str  # the scan that found it
    scanned_at: datetime | None


class TroubleTopic(BaseModel):
    key: str
    scan: str  # the scan button that refreshes what it looks at ("health": the 5-minute check)
    rules: list[str]
    found: list[TroubleFound]


class TroubleOut(BaseModel):
    checked_at: datetime
    topics: list[TroubleTopic]


@router.get("")
async def found(db: DbSession, _: AdminUser) -> TroubleOut:
    """Each topic with what it finds now, from what the scans stored (no cluster is asked anything)."""
    by_topic: dict[str, list[TroubleFound]] = {key: [] for key in troubleshooting.TOPICS}
    for item in await troubleshooting.found(db):
        finding = item.finding
        by_topic[item.topic].append(
            TroubleFound(
                rule=finding.rule,
                rule_title=t(RULES[finding.rule].title),
                cluster_id=item.cluster.id,
                cluster=item.cluster.name,
                environment=item.cluster.environment.name,
                severity=finding.severity,
                title=troubleshooting.text(finding.title) or "",
                detail=troubleshooting.text(finding.detail) or "",
                fix=troubleshooting.text(finding.fix, isolate=False),
                fix_note=troubleshooting.text(finding.fix_note),
                evidence=finding.evidence or {},
                apply=TroubleApply(
                    automation=item.apply.automation,
                    name=troubleshooting.automation_name(item.apply.automation),
                    values=item.apply.values,
                )
                if item.apply
                else None,
                server=TroubleServer(**item.server) if item.server else None,
                scan=item.scan,
                scanned_at=item.scanned_at,
            )
        )
    order = {"critical": 0, "warning": 1, "info": 2}
    return TroubleOut(
        checked_at=datetime.now(UTC),
        topics=[
            TroubleTopic(
                key=key,
                scan=scan,
                rules=list(rules),
                found=sorted(by_topic[key], key=lambda f: (order.get(f.severity, 3), f.cluster, f.title)),
            )
            for key, (rules, scan) in troubleshooting.TOPICS.items()
        ],
    )
