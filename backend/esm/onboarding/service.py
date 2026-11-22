"""Onboarding requests and the database: numbering, cluster facts, recommendations, AD groups, projects."""

import asyncio
import json
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from esm.auth import directory, directory_config
from esm.clusters import cluster_connection, secret_box
from esm.config import Settings
from esm.crypto import MasterKeyMissing
from esm.db.models import (
    Cluster,
    Environment,
    EsNode,
    EsObject,
    OnboardingRequest,
    Project,
    ProjectMember,
    ProvisioningPlan,
    RequestActivity,
    User,
)
from esm.es.api import parse_version
from esm.es.client import ESClient, ESError, ESUnavailable
from esm.i18n import N_, t
from esm.onboarding import provision
from esm.onboarding.form import RequestForm, missing, missing_to_retire
from esm.onboarding.infer import sample_size
from esm.onboarding.plan import Step
from esm.onboarding.recommend import (
    ClusterFacts,
    DatasetSetup,
    Fit,
    Overrides,
    capacity_fit,
    cluster_facts,
    recommend,
)

log = structlog.get_logger("esm.onboarding")

EDITABLE = frozenset({"draft", "changes_requested"})
UNDER_REVIEW = frozenset({"submitted", "in_review"})
CLOSED = frozenset({"active", "rejected", "cancelled"})
# A preview for teams when the portal knows no cluster yet.
GENERIC = ClusterFacts(0, N_("a typical cluster"), (9, 0, 0), None, 3, False, 0.0, 0)
FIT_ORDER = {"good": 0, "tight": 1, "full": 2}


async def next_number(db: AsyncSession, now: datetime) -> str:
    prefix = f"REQ-{now.year}-"
    last = await db.scalar(
        select(func.max(OnboardingRequest.number)).where(OnboardingRequest.number.like(f"{prefix}%"))
    )
    sequence = int(last.rsplit("-", 1)[1]) + 1 if last else 1
    return f"{prefix}{sequence:04d}"


def form_of(req: OnboardingRequest) -> RequestForm:
    return RequestForm.model_validate(req.form or {})


def overrides_of(req: OnboardingRequest) -> Overrides:
    return Overrides.model_validate(req.overrides or {})


KINDS = ("new", "change", "retire")
SET_UP = frozenset({"new", "change"})  # the kinds whose setup a later change starts from


async def current_setup(db: AsyncSession, project_id: int) -> OnboardingRequest | None:
    """The request whose setup the project has now: its latest new or change request that is set up."""
    return await db.scalar(
        select(OnboardingRequest)
        .where(
            OnboardingRequest.project_id == project_id,
            OnboardingRequest.kind.in_(SET_UP),
            OnboardingRequest.status == "active",
        )
        .order_by(OnboardingRequest.decided_at.desc().nulls_last(), OnboardingRequest.id.desc())
        .limit(1)
    )


async def change_problems(db: AsyncSession, req: OnboardingRequest, form: RequestForm) -> list[str]:
    """What a change request may not change: the project's short name, and the datasets it already has."""
    out: list[str] = []
    project = await db.get(Project, req.project_id) if req.project_id else None
    if project is not None and form.project.slug != project.slug:
        out.append(t("The short name of an existing project cannot change ({slug})", slug=project.slug))
    base = await db.get(OnboardingRequest, req.base_request_id) if req.base_request_id else None
    if base is not None:
        kept = {d.name for d in form.datasets}
        for dataset in form_of(base).datasets:
            if dataset.name and dataset.name not in kept:
                out.append(
                    t(
                        "Dataset {name} is set up: a change cannot remove it. To stop it, ask the DBA team.",
                        name=dataset.name,
                    )
                )
    return out


async def problems(
    db: AsyncSession, req: OnboardingRequest, form: RequestForm, user: User, admin: bool
) -> list[str]:
    """What stops the request from being submitted: missing answers, or a project name that is taken."""
    if req.kind == "retire":
        return missing_to_retire(form)
    if req.kind == "change":
        return missing(form) + await change_problems(db, req, form)
    out = missing(form)
    slug = form.project.slug
    if slug and req.project_id is None:
        project = await db.scalar(select(Project).where(Project.slug == slug))
        if project is not None and not admin:
            member = await db.get(ProjectMember, (project.id, user.id))
            if member is None:
                out.append(
                    t(
                        "A project named {slug} exists and you are not in it: ask its team to add you, or "
                        "choose another short name.",
                        slug=slug,
                    )
                )
        other = await db.scalar(
            select(OnboardingRequest.number).where(
                OnboardingRequest.id != req.id,
                OnboardingRequest.project_id.is_(None),
                OnboardingRequest.status.in_(UNDER_REVIEW | {"approved", "provisioning"}),
                OnboardingRequest.form["project"]["slug"].astext == slug,
            )
        )
        if other:
            out.append(
                t("Request {other} is already asking for a project named {slug}.", other=other, slug=slug),
            )
    return out


def missing_for_approval(form: RequestForm, kind: str = "new") -> list[str]:
    """What a DBA cannot approve without (the same as for submitting)."""
    return missing_to_retire(form) if kind == "retire" else missing(form)


async def all_cluster_facts(db: AsyncSession) -> list[ClusterFacts]:
    clusters = (
        await db.execute(
            select(Cluster, Environment.slug)
            .join(Environment, Environment.id == Cluster.environment_id)
            .where(Cluster.enabled.is_(True))
            .order_by(Cluster.name)
        )
    ).all()
    nodes: dict[int, list[tuple[list[str], dict[str, Any]]]] = defaultdict(list)
    for node in await db.scalars(select(EsNode).where(EsNode.left_at.is_(None))):
        nodes[node.cluster_id].append((list(node.roles or []), dict(node.stats or {})))
    max_shards: dict[int, int | None] = {}
    rows = await db.scalars(
        select(EsObject).where(EsObject.kind == "cluster_settings", EsObject.deleted_at.is_(None))
    )
    for row in rows:
        body = row.body or {}
        value = (body.get("transient") or {}).get("cluster.max_shards_per_node") or (
            body.get("persistent") or {}
        ).get("cluster.max_shards_per_node")
        max_shards[row.cluster_id] = int(value) if value else None
    return [
        cluster_facts(
            c.id,
            c.name,
            parse_version(c.version or ""),
            c.license_type,
            nodes[c.id],
            max_shards.get(c.id),
            environment,
        )
        for c, environment in clusters
        if c.version
    ]


def with_sample_sizes(form: RequestForm) -> RequestForm:
    """Each dataset's average document size from its sample, when the team did not give one."""
    datasets = []
    for dataset in form.datasets:
        if dataset.sample and not dataset.avg_doc_bytes:
            try:
                sample = json.loads(dataset.sample)
            except ValueError:
                sample = None
            if isinstance(sample, dict):
                dataset = dataset.model_copy(update={"avg_doc_bytes": sample_size(sample)})
        datasets.append(dataset)
    return form.model_copy(update={"datasets": datasets})


def setups_for(
    form: RequestForm, facts: ClusterFacts, number: str, overrides: Overrides
) -> list[DatasetSetup]:
    return [
        recommend(
            form.project.slug or "project",
            dataset,
            request_number=number,
            facts=facts,
            overrides=overrides.datasets.get(dataset.name),
        )
        for dataset in with_sample_sizes(form).datasets
        if dataset.name
    ]


@dataclass
class Recommendation:
    facts: ClusterFacts
    setups: list[DatasetSetup]
    fits: list[Fit] = field(default_factory=list)  # every cluster, best first


async def recommendation(
    db: AsyncSession, req: OnboardingRequest, settings: Settings, cluster_id: int | None = None
) -> Recommendation:
    form, overrides = form_of(req), overrides_of(req)
    facts = await all_cluster_facts(db)
    per_cluster = {f.id: setups_for(form, f, req.number, overrides) for f in facts}
    fits = sorted(
        (capacity_fit(f, per_cluster[f.id]) for f in facts),
        key=lambda fit: (FIT_ORDER[fit.level], -fit.free_disk_gb),
    )
    wanted = cluster_id or req.target_cluster_id or (fits[0].cluster_id if fits else None)
    chosen = next((f for f in facts if f.id == wanted), None)
    if chosen is None:
        generic = replace(GENERIC, name=t(GENERIC.name), environment=settings.portal_environment or "default")
        return Recommendation(generic, setups_for(form, generic, req.number, overrides), fits)
    return Recommendation(chosen, per_cluster[chosen.id], fits)


def wanted_groups(form: RequestForm) -> list[str]:
    """AD groups whose members read the data: the team's own (when people use Kibana) and any others."""
    groups = (form.project.directory_groups if form.access.kibana else []) + form.access.reader_groups
    return list(dict.fromkeys(g.strip() for g in groups if g.strip()))


async def group_dns(db: AsyncSession, settings: Settings, groups: list[str]) -> tuple[list[str], list[str]]:
    """Distinguished names for Elasticsearch role mappings (which match DNs): names are looked up in AD."""
    dns = [g for g in groups if "=" in g]
    names = [g for g in groups if "=" not in g]
    warnings: list[str] = []
    if not names:
        return dns, warnings
    config, encrypted = await directory_config.load(db)
    if not (config.urls and encrypted):
        return dns, [
            t(
                "AD group {n}: no directory is set up to find its DN; enter the DN instead.",
                n=n,
            )
            for n in names
        ]
    try:
        password = str(secret_box(settings).decrypt(encrypted).get("password", ""))
    except MasterKeyMissing as exc:
        return dns, [str(exc)]
    connect = directory.connector(config, settings.ca_bundle)
    for name in names:
        try:
            found = await asyncio.to_thread(directory.search_groups, config, password, name, connect)
        except directory.DirectoryError as exc:
            warnings.append(t("AD group {name}: {exc}", name=name, exc=exc))
            continue
        match = next((dn for dn, cn in found if cn.lower() == name.lower()), None)
        if match:
            dns.append(match)
        else:
            warnings.append(t("AD group {name} was not found in the directory.", name=name))
    return list(dict.fromkeys(dns)), warnings


async def ensure_project(
    db: AsyncSession, req: OnboardingRequest, form: RequestForm, requester: User | None
) -> Project:
    """The portal project of the request: created on approval (the requester owns it), or the existing one."""
    project = await db.get(Project, req.project_id) if req.project_id else None
    if project is None:
        project = await db.scalar(select(Project).where(Project.slug == form.project.slug))
    if project is None:
        spec = form.project
        project = Project(
            slug=spec.slug,
            name=spec.name,
            team=spec.team,
            description=spec.description,
            criticality=spec.criticality,
            classification=spec.classification,
            contacts=[c.model_dump(exclude_none=True) for c in spec.contacts if c.name],
            directory_groups=list(spec.directory_groups),
        )
        db.add(project)
        await db.flush()
        if requester is not None:
            db.add(ProjectMember(project_id=project.id, user_id=requester.id, role="owner", source="manual"))
    else:
        known = list(project.directory_groups or [])
        project.directory_groups = known + [g for g in form.project.directory_groups if g not in known]
        if req.kind == "change":  # the team's new answers about the project itself
            spec = form.project
            project.name = spec.name or project.name
            project.team = spec.team
            project.description = spec.description
            project.criticality = spec.criticality
            project.classification = spec.classification
            project.contacts = [c.model_dump(exclude_none=True) for c in spec.contacts if c.name]
    req.project_id = project.id
    return project


def activity(db: AsyncSession, req: OnboardingRequest, user: User | None, **values: Any) -> None:
    db.add(
        RequestActivity(
            request_id=req.id,
            user_id=user.id if user else None,
            username=user.username if user else None,
            **values,
        )
    )


def move(
    db: AsyncSession, req: OnboardingRequest, user: User | None, to: str, comment: str | None = None
) -> None:
    """Change the request's status, and record who did it (None: the portal itself)."""
    activity(db, req, user, kind="status", body=comment or None, from_status=req.status, to_status=to)
    req.status = to
    req.updated_at = datetime.now(UTC)


ACCESS_KINDS = ("role", "role_mapping", "api_key")
ACCESS_ELSEWHERE = N_(
    "The project's access ended on this cluster, and it still has access on other clusters. It is retired "
    "when no cluster has its access: open a retire request for each."
)


async def access_clusters(db: AsyncSession, project: Project) -> list[tuple[int, str]]:
    """The clusters where the portal last saw access ES Manager made for the project (its roles, role mappings
    or active API keys): what retire requests end, one cluster each. A cluster where a retire request of the
    project was set up after the portal last looked there is done. Clusters it no longer collects are left
    out."""
    seen = await db.execute(
        select(Cluster.id, Cluster.name, func.max(EsObject.last_seen_at))
        .join(EsObject, EsObject.cluster_id == Cluster.id)
        .where(
            Cluster.enabled.is_(True),
            EsObject.kind.in_(ACCESS_KINDS),
            EsObject.deleted_at.is_(None),
            EsObject.body["metadata"]["managed_by"].astext == "esm",
            EsObject.body["metadata"]["project"].astext == project.slug,
        )
        .group_by(Cluster.id, Cluster.name)
        .order_by(Cluster.name)
    )
    ended: dict[int, datetime | None] = {
        cluster_id: verified_at
        for cluster_id, verified_at in (
            await db.execute(
                select(ProvisioningPlan.cluster_id, func.max(ProvisioningPlan.verified_at))
                .join(OnboardingRequest, OnboardingRequest.id == ProvisioningPlan.request_id)
                .where(
                    OnboardingRequest.project_id == project.id,
                    OnboardingRequest.kind == "retire",
                    ProvisioningPlan.verified_at.is_not(None),
                )
                .group_by(ProvisioningPlan.cluster_id)
            )
        ).all()
    }
    return [
        (cluster_id, name)
        for cluster_id, name, last_seen in seen.all()
        if (done := ended.get(cluster_id)) is None or (last_seen is not None and last_seen > done)
    ]


async def retire_project(db: AsyncSession, req: OnboardingRequest, cluster_id: int) -> None:
    """A retire request is set up on its cluster. The project is retired once no other cluster has access ES
    Manager made for it; its data stays until the DBA team deletes it."""
    project = await db.get(Project, req.project_id) if req.project_id else None
    if project is None or project.retired_at is not None:
        return
    if any(other != cluster_id for other, _ in await access_clusters(db, project)):
        # Stored as written, and shown in the reader's language: the request lists the clusters.
        activity(db, req, None, kind="comment", body=ACCESS_ELSEWHERE)
        return
    project.retired_at, project.retired_by = datetime.now(UTC), req.decided_by


async def record_verification(
    db: AsyncSession, req: OnboardingRequest, row: ProvisioningPlan, checks: list[dict[str, Any]]
) -> None:
    """Keep a verification, and mark the request set up when everything is on the cluster."""
    row.verification = checks
    if all(c["ok"] for c in checks):
        row.status = "verified"
        row.verified_at = datetime.now(UTC)
        if req.status in ("approved", "provisioning"):
            move(db, req, None, "active", t("ES Manager found everything on the cluster."))
            if req.kind == "retire":
                await retire_project(db, req, row.cluster_id)


async def verify_pending(sessionmaker: async_sessionmaker[AsyncSession], settings: Settings) -> int:
    """Check the clusters of applied or exported plans; returns how many requests became set up."""
    done = 0
    async with sessionmaker() as db:
        newer = aliased(ProvisioningPlan)
        latest = (
            select(func.max(newer.id))
            .where(newer.request_id == ProvisioningPlan.request_id)
            .correlate(ProvisioningPlan)
            .scalar_subquery()
        )
        rows = (
            await db.execute(
                select(ProvisioningPlan, OnboardingRequest)
                .join(OnboardingRequest, OnboardingRequest.id == ProvisioningPlan.request_id)
                .where(
                    ProvisioningPlan.id == latest,
                    ProvisioningPlan.status.in_(("exported", "applied")),
                    OnboardingRequest.status == "provisioning",
                )
            )
        ).all()
        for row, req in rows:
            cluster = await db.get(Cluster, row.cluster_id)
            if cluster is None or not cluster.enabled:
                continue
            try:
                conn = cluster_connection(cluster, secret_box(settings))
                async with ESClient(conn, ca_bundle=settings.ca_bundle) as es:
                    checks = await provision.verify(es, [Step.from_dict(s) for s in row.steps], req.number)
            except (ESError, ESUnavailable, MasterKeyMissing) as exc:
                log.warning("onboarding.verify_failed", request=req.number, error=str(exc))
                continue
            await record_verification(db, req, row, checks)
            done += req.status == "active"
        await db.commit()
    return done
