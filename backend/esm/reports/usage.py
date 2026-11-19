"""Showback (what each project uses) and how long onboarding requests take."""

import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from esm.advisor.facts import user_family
from esm.db.models import Cluster, EsFamily, OnboardingRequest, Project, RequestActivity
from esm.i18n import N_, t
from esm.telemetry.store import TelemetryStore

UNOWNED = N_("(no project)")
OPEN_STATUSES = ("submitted", "in_review", "changes_requested", "approved", "provisioning")


@dataclass
class ProjectUsage:
    project_id: int | None
    project: str
    name: str
    patterns: int
    indices: int
    shards: int
    docs: int
    store_bytes: int
    primary_bytes: int
    share: float  # of all stored bytes in these clusters
    indexing_rate: float
    search_rate: float
    requests: int | None  # audit-log requests on its data in the time (None: no audit data)
    clusters: list[str]


async def showback(
    db: AsyncSession, store: TelemetryStore | None, start: datetime, end: datetime
) -> list[ProjectUsage]:
    projects = {p.id: p for p in await db.scalars(select(Project))}
    clusters = {c.id: c.name for c in await db.scalars(select(Cluster))}
    families = [
        f for f in await db.scalars(select(EsFamily).where(EsFamily.deleted_at.is_(None))) if user_family(f)
    ]
    total = sum(f.store_bytes for f in families) or 1
    grouped: dict[int | None, list[EsFamily]] = defaultdict(list)
    for family in families:
        grouped[family.project_id if family.project_id in projects else None].append(family)
    requests = await _requests_by_project(store, grouped, start, end) if store else {}
    out = []
    for project_id, members in grouped.items():
        project = projects.get(project_id) if project_id else None
        out.append(
            ProjectUsage(
                project_id=project_id,
                project=project.slug if project else t(UNOWNED),
                name=project.name if project else t("Index patterns no project owns"),
                patterns=len(members),
                indices=sum(f.index_count for f in members),
                shards=sum(f.shards for f in members),
                docs=sum(f.docs_count for f in members),
                store_bytes=sum(f.store_bytes for f in members),
                primary_bytes=sum(f.pri_store_bytes for f in members),
                share=round(sum(f.store_bytes for f in members) / total, 4),
                indexing_rate=round(sum(f.indexing_rate or 0 for f in members), 2),
                search_rate=round(sum(f.search_rate or 0 for f in members), 2),
                requests=requests.get(project_id, 0) if store else None,
                clusters=sorted({clusters.get(f.cluster_id, "?") for f in members}),
            )
        )
    out.sort(key=lambda u: (u.project_id is None, -u.store_bytes))
    return out


async def _requests_by_project(
    store: TelemetryStore, grouped: dict[int | None, list[EsFamily]], start: datetime, end: datetime
) -> dict[int | None, int]:
    """Requests the audit log counted on each project's index patterns."""
    owner = {(str(f.cluster_id), f.key): pid for pid, members in grouped.items() for f in members}
    data = await store.search(
        "audit-activity",
        {
            "size": 0,
            "query": {"range": {"@timestamp": {"gte": start.isoformat(), "lte": end.isoformat()}}},
            "aggs": {
                "targets": {
                    "multi_terms": {
                        "terms": [{"field": "cluster.id"}, {"field": "target.family"}],
                        "size": 5000,
                    },
                    "aggs": {"n": {"sum": {"field": "requests"}}},
                }
            },
        },
    )
    counts: dict[int | None, int] = defaultdict(int)
    for bucket in ((data.get("aggregations") or {}).get("targets") or {}).get("buckets", []):
        key = (str(bucket["key"][0]), bucket["key"][1])
        if key in owner:
            counts[owner[key]] += int(bucket["n"]["value"] or 0)
    return counts


def _hours(start: datetime | None, end: datetime | None) -> float | None:
    return round((end - start).total_seconds() / 3600, 1) if start and end else None


def _stats(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "median_hours": None, "p90_hours": None}
    ordered = sorted(values)
    p90 = ordered[min(len(ordered) - 1, round(0.9 * (len(ordered) - 1)))]
    return {
        "count": len(values),
        "median_hours": round(statistics.median(ordered), 1),
        "p90_hours": round(p90, 1),
    }


async def request_times(db: AsyncSession) -> dict[str, Any]:
    """From sent to first review, to decision, and to set up; and what waits now."""
    requests = list(
        await db.scalars(select(OnboardingRequest).where(OnboardingRequest.submitted_at.is_not(None)))
    )
    moves: dict[int, list[RequestActivity]] = defaultdict(list)
    for activity in await db.scalars(
        select(RequestActivity).where(RequestActivity.kind == "status").order_by(RequestActivity.created_at)
    ):
        moves[activity.request_id].append(activity)
    now = datetime.now(UTC)
    rows: list[dict[str, Any]] = []
    for request in requests:
        steps = moves.get(request.id, [])

        def first(status: str, steps: list[RequestActivity] = steps) -> datetime | None:
            return next((a.created_at for a in steps if a.to_status == status), None)

        reviewed = first("in_review") or first("changes_requested") or first("approved") or first("rejected")
        decided = first("approved") or first("rejected")
        active = first("active")
        rows.append(
            {
                "number": request.number,
                "title": request.title,
                "status": request.status,
                "submitted_at": request.submitted_at,
                "to_review_hours": _hours(request.submitted_at, reviewed),
                "to_decision_hours": _hours(request.submitted_at, decided),
                "to_setup_hours": _hours(decided, active) if first("approved") else None,
                "waiting_hours": _hours(request.submitted_at, now)
                if request.status in OPEN_STATUSES
                else None,
                "decided_by": request.decided_by,
            }
        )
    rows.sort(key=lambda r: r["submitted_at"], reverse=True)

    def measured(name: str) -> list[float]:
        return [r[name] for r in rows if r[name] is not None]

    return {
        "stages": {
            "to_review": _stats(measured("to_review_hours")),
            "to_decision": _stats(measured("to_decision_hours")),
            "to_setup": _stats(measured("to_setup_hours")),
        },
        "waiting": sorted(
            [r for r in rows if r["waiting_hours"] is not None],
            key=lambda r: r["waiting_hours"],
            reverse=True,
        ),
        "requests": rows,
    }
