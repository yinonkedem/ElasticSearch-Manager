"""Everything the rules look at, loaded once per run from what collection stored (nothing asks a cluster)."""

import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from esm.db.models import (
    AuditPrincipal,
    AuditSource,
    ChangeEvent,
    Cluster,
    ClusterState,
    EsDataStream,
    EsFamily,
    EsIndex,
    EsNode,
    EsObject,
    OnboardingRequest,
    Project,
)
from esm.es.api import parse_version
from esm.onboarding.form import Dataset, RequestForm
from esm.onboarding.recommend import names

RECENT = timedelta(days=7)
DEFAULT_MAX_SHARDS_PER_NODE = 1000
# Requests whose setup is (being) on a cluster: their declared retention and volume are commitments.
COMMITTED = ("provisioning", "active")


def is_data_node(roles: list[str] | None) -> bool:
    return any(r.startswith("data") and r != "data_frozen" for r in roles or [])


def user_index(index: EsIndex) -> bool:
    """Indices people own: not Elasticsearch's own system and hidden indices."""
    return not (index.system or index.hidden or index.name.startswith("."))


def user_family(family: EsFamily) -> bool:
    return not family.hidden and family.kind != "system" and not family.name.startswith(".")


@dataclass
class Commitment:
    """What a team declared for one dataset in its onboarding request."""

    project_id: int | None
    request: str
    dataset: Dataset
    family_key: str


@dataclass
class ClusterFacts:
    cluster: Cluster
    environment: str
    production: bool
    now: datetime
    nodes: list[EsNode] = field(default_factory=list)
    left_nodes: list[EsNode] = field(default_factory=list)  # left the cluster in the last 7 days
    indices: list[EsIndex] = field(default_factory=list)
    families: list[EsFamily] = field(default_factory=list)
    data_streams: dict[str, EsDataStream] = field(default_factory=dict)
    objects: dict[str, list[EsObject]] = field(default_factory=lambda: defaultdict(list))
    summary: dict[str, Any] = field(default_factory=dict)
    max_shards_per_node: int = DEFAULT_MAX_SHARDS_PER_NODE
    changes: list[ChangeEvent] = field(default_factory=list)  # the last 7 days
    audit_since: datetime | None = None  # its oldest audit event read; None: no audit log read
    audit_seen_at: datetime | None = None  # when its audit events were last read
    principals: dict[str, AuditPrincipal] = field(default_factory=dict)
    projects: dict[int, Project] = field(default_factory=dict)
    commitments: list[Commitment] = field(default_factory=list)

    @property
    def version(self) -> tuple[int, int, int]:
        return parse_version(self.cluster.version or "")

    @property
    def data_nodes(self) -> list[EsNode]:
        return [n for n in self.nodes if is_data_node(n.roles)]

    def family_indices(self) -> dict[str, list[EsIndex]]:
        grouped: dict[str, list[EsIndex]] = defaultdict(list)
        for index in self.indices:
            if index.family_key:
                grouped[index.family_key].append(index)
        return grouped

    def family(self, key: str | None) -> EsFamily | None:
        return next((f for f in self.families if f.key == key), None) if key else None


@dataclass
class FleetFacts:
    clusters: list[Cluster]
    now: datetime

    def environment_of(self, cluster_id: int | None) -> str | None:
        found = next((c for c in self.clusters if c.id == cluster_id), None)
        return found.environment.slug if found else None


def _max_shards(settings: EsObject | None) -> int:
    body = settings.body if settings else {}
    for scope in ("transient", "persistent"):
        value = (body.get(scope) or {}).get("cluster.max_shards_per_node")
        if value:
            try:
                return int(value)
            except (TypeError, ValueError):
                continue
    return DEFAULT_MAX_SHARDS_PER_NODE


def _commitments(requests: list[OnboardingRequest], cluster: Cluster) -> list[Commitment]:
    out = []
    for request in requests:
        try:
            form = RequestForm.model_validate(request.form or {})
        except ValueError:
            continue
        for dataset in form.datasets:
            name, _template, _index = names(form.project.slug, dataset, cluster.environment.slug)
            key = f"ds:{name}" if dataset.time_based else f"alias:{name}"
            out.append(Commitment(request.project_id, request.number, dataset, key))
    return out


async def load_cluster(db: AsyncSession, cluster: Cluster, now: datetime | None = None) -> ClusterFacts:
    now = now or datetime.now(UTC)
    cid = cluster.id
    facts = ClusterFacts(
        cluster=cluster,
        environment=cluster.environment.slug,
        production=cluster.environment.is_production,
        now=now,
    )
    facts.nodes = list(
        await db.scalars(select(EsNode).where(EsNode.cluster_id == cid, EsNode.left_at.is_(None)))
    )
    facts.left_nodes = list(
        await db.scalars(
            select(EsNode).where(
                EsNode.cluster_id == cid, EsNode.left_at.is_not(None), EsNode.left_at >= now - RECENT
            )
        )
    )
    facts.indices = list(
        await db.scalars(select(EsIndex).where(EsIndex.cluster_id == cid, EsIndex.deleted_at.is_(None)))
    )
    facts.families = list(
        await db.scalars(select(EsFamily).where(EsFamily.cluster_id == cid, EsFamily.deleted_at.is_(None)))
    )
    facts.data_streams = {
        ds.name: ds
        for ds in await db.scalars(
            select(EsDataStream).where(EsDataStream.cluster_id == cid, EsDataStream.deleted_at.is_(None))
        )
    }
    for row in await db.scalars(
        select(EsObject).where(EsObject.cluster_id == cid, EsObject.deleted_at.is_(None))
    ):
        facts.objects[row.kind].append(row)
    state = await db.get(ClusterState, cid)
    facts.summary = dict(state.summary or {}) if state else {}
    facts.max_shards_per_node = _max_shards(next(iter(facts.objects.get("cluster_settings", [])), None))
    facts.changes = list(
        await db.scalars(
            select(ChangeEvent).where(ChangeEvent.cluster_id == cid, ChangeEvent.ts >= now - RECENT)
        )
    )
    for source in await db.scalars(select(AuditSource).where(AuditSource.enabled.is_(True))):
        entry = ((source.stats or {}).get("clusters") or {}).get(str(cid))
        if isinstance(entry, dict) and entry.get("from"):
            since = datetime.fromisoformat(entry["from"])
            facts.audit_since = min(facts.audit_since or since, since)
            if entry.get("seen_at"):
                seen = datetime.fromisoformat(entry["seen_at"])
                facts.audit_seen_at = max(facts.audit_seen_at or seen, seen)
    facts.principals = {
        p.key: p for p in await db.scalars(select(AuditPrincipal).where(AuditPrincipal.cluster_id == cid))
    }
    facts.projects = {p.id: p for p in await db.scalars(select(Project))}
    requests = list(
        await db.scalars(
            select(OnboardingRequest).where(
                OnboardingRequest.target_cluster_id == cid, OnboardingRequest.status.in_(COMMITTED)
            )
        )
    )
    facts.commitments = _commitments(requests, cluster)
    return facts


def summarize(value: Any, limit: int = 400) -> str:
    text = json.dumps(value, default=str)
    return text if len(text) <= limit else text[: limit - 1] + "…"
