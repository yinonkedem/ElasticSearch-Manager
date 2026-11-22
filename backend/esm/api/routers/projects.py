"""Projects (customer teams), what they own, who works on them, and index patterns nobody owns yet."""

import re
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from esm import ownership
from esm.api.access import can_view_project, member_projects, sees_everything
from esm.api.deps import AdminUser, AnyUser, DbSession, ViewerUser, client_ip
from esm.api.routers.catalog import EventOut, FamilyOut, _event_out, family_out, project_slugs
from esm.api.routers.fleet import RangeName
from esm.db.models import (
    ChangeEvent,
    Cluster,
    EsFamily,
    EsIndex,
    EsObject,
    FamilyAssignment,
    OwnershipRule,
    Project,
    ProjectMember,
    User,
)
from esm.i18n import t
from esm.portal_audit import record
from esm.reports.naming import load_naming
from esm.telemetry.reader import FAMILY_SERIES

router = APIRouter(prefix="/api", tags=["projects"])

Criticality = Literal["low", "medium", "high", "critical"]
Classification = Literal["public", "internal", "confidential", "restricted"]
ALIAS = r"^[a-z0-9][a-z0-9_.-]{0,63}$"


class Contact(BaseModel):
    role: Literal["lead", "technical", "on_call", "other"] = "technical"
    name: str = Field(min_length=1, max_length=128)
    email: str | None = Field(default=None, max_length=256)
    phone: str | None = Field(default=None, max_length=64)


class ProjectFields(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=4000)
    team: str | None = Field(default=None, max_length=128)
    criticality: Criticality | None = None
    classification: Classification | None = None
    contacts: list[Contact] | None = Field(default=None, max_length=20)
    # Other names the team's objects use (in _meta, role or index names): matched like the slug.
    aliases: list[str] | None = Field(default=None, max_length=20)
    # AD groups (DN or name) whose members belong to the project; kept in step at each sign-in.
    directory_groups: list[str] | None = Field(default=None, max_length=20)

    @field_validator("directory_groups")
    @classmethod
    def _groups(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = sorted({g.strip() for g in value if g.strip()}, key=str.lower)
        if any(len(g) > 512 for g in cleaned):
            raise ValueError(t("A group name or DN is too long"))
        return cleaned

    @field_validator("aliases")
    @classmethod
    def _aliases(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = sorted({a.strip().lower() for a in value if a.strip()})
        for alias in cleaned:
            if not re.fullmatch(ALIAS, alias):
                raise ValueError(
                    t("'{alias}' is not a short name (lowercase letters, digits, - _ .)", alias=alias)
                )
        return cleaned


class ProjectIn(ProjectFields):
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    name: str = Field(min_length=1, max_length=128)


class ProjectOut(BaseModel):
    id: int
    slug: str
    name: str
    description: str | None
    team: str | None
    criticality: str
    classification: str
    contacts: list[dict[str, Any]]
    aliases: list[str]
    directory_groups: list[str]
    patterns: int
    indices: int
    docs: int
    store_bytes: int
    indexing_rate: float
    search_rate: float
    members: int
    retired_at: datetime | None = None  # retired: access off, the data stays until the DBA team deletes it


async def _totals(db: AsyncSession) -> tuple[dict[int, tuple[Any, ...]], dict[int, int]]:
    rows = await db.execute(
        select(
            EsFamily.project_id,
            func.count(),
            func.coalesce(func.sum(EsFamily.index_count), 0),
            func.coalesce(func.sum(EsFamily.docs_count), 0),
            func.coalesce(func.sum(EsFamily.store_bytes), 0),
            func.coalesce(func.sum(EsFamily.indexing_rate), 0.0),
            func.coalesce(func.sum(EsFamily.search_rate), 0.0),
        )
        .where(EsFamily.project_id.is_not(None), EsFamily.deleted_at.is_(None))
        .group_by(EsFamily.project_id)
    )
    totals: dict[int, tuple[Any, ...]] = {row[0]: tuple(row[1:]) for row in rows if row[0] is not None}
    members = dict(
        (pid, n)
        for pid, n in await db.execute(
            select(ProjectMember.project_id, func.count()).group_by(ProjectMember.project_id)
        )
    )
    return totals, members


def _out(project: Project, totals: tuple[Any, ...] | None, members: int) -> ProjectOut:
    patterns, indices, docs, size, indexing, search = totals or (0, 0, 0, 0, 0.0, 0.0)
    return ProjectOut(
        id=project.id,
        slug=project.slug,
        name=project.name,
        description=project.description,
        team=project.team,
        criticality=project.criticality,
        classification=project.classification,
        contacts=project.contacts or [],
        aliases=project.aliases or [],
        directory_groups=project.directory_groups or [],
        patterns=int(patterns),
        indices=int(indices),
        docs=int(docs),
        store_bytes=int(size),
        indexing_rate=round(float(indexing), 3),
        search_rate=round(float(search), 3),
        members=members,
        retired_at=project.retired_at,
    )


async def _project_or_404(db: AsyncSession, project_id: int) -> Project:
    project = await db.get(Project, project_id)
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Project not found"))
    return project


async def _visible_project(db: AsyncSession, user: User, project_id: int) -> Project:
    project = await _project_or_404(db, project_id)
    if not await can_view_project(db, user, project_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, t("You are not a member of this project"))
    return project


@router.get("/projects")
async def list_projects(db: DbSession, user: AnyUser) -> list[ProjectOut]:
    """Every project for admins and viewers; a developer's own projects."""
    query = select(Project).order_by(Project.name)
    if not sees_everything(user):
        query = query.where(Project.id.in_(await member_projects(db, user)))
    totals, members = await _totals(db)
    return [_out(p, totals.get(p.id), members.get(p.id, 0)) for p in await db.scalars(query)]


@router.get("/me/projects")
async def my_projects(db: DbSession, user: AnyUser) -> list[ProjectOut]:
    """The projects the signed-in user is a member of."""
    mine = await member_projects(db, user)
    totals, members = await _totals(db)
    rows = await db.scalars(select(Project).where(Project.id.in_(mine)).order_by(Project.name))
    return [_out(p, totals.get(p.id), members.get(p.id, 0)) for p in rows]


@router.post("/projects", status_code=status.HTTP_201_CREATED)
async def create_project(body: ProjectIn, request: Request, db: DbSession, admin: AdminUser) -> ProjectOut:
    if await db.scalar(select(Project.id).where(Project.slug == body.slug)):
        raise HTTPException(status.HTTP_409_CONFLICT, t("A project '{slug}' already exists", slug=body.slug))
    values = body.model_dump(exclude_none=True)
    values["contacts"] = [c.model_dump(exclude_none=True) for c in body.contacts or []]
    project = Project(**values)
    db.add(project)
    await db.flush()
    await ownership.assign_owners(db)  # its _meta and name may already claim index patterns
    record(
        db,
        "project.create",
        user=admin,
        target_type="project",
        target_id=project.id,
        details={"slug": body.slug},
        ip=client_ip(request),
    )
    await db.commit()
    totals, members = await _totals(db)
    return _out(project, totals.get(project.id), members.get(project.id, 0))


@router.patch("/projects/{project_id}")
async def update_project(
    project_id: int, body: ProjectFields, request: Request, db: DbSession, admin: AdminUser
) -> ProjectOut:
    project = await _project_or_404(db, project_id)
    changes = body.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if key == "contacts":
            value = [c.model_dump(exclude_none=True) for c in body.contacts or []]
        setattr(project, key, value)
    await db.flush()
    if "aliases" in changes:
        await ownership.assign_owners(db)
    record(
        db,
        "project.update",
        user=admin,
        target_type="project",
        target_id=project.id,
        details={"fields": sorted(changes)},
        ip=client_ip(request),
    )
    await db.commit()
    totals, members = await _totals(db)
    return _out(project, totals.get(project.id), members.get(project.id, 0))


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(project_id: int, request: Request, db: DbSession, admin: AdminUser) -> Response:
    project = await _project_or_404(db, project_id)
    await db.delete(project)  # its rules, assignments and memberships go with it
    await db.flush()
    await ownership.assign_owners(db)
    record(
        db,
        "project.delete",
        user=admin,
        target_type="project",
        target_id=project_id,
        details={"slug": project.slug},
        ip=client_ip(request),
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- one project
class MemberOut(BaseModel):
    user_id: int
    username: str
    display_name: str | None
    roles: list[str]
    role: str
    source: str  # manual | directory (from a project AD group)


class RuleOut(BaseModel):
    id: int
    kind: str = "pattern"  # pattern | system
    pattern: str
    cluster_id: int | None
    cluster: str | None
    priority: int
    note: str | None
    created_by: str | None
    created_at: datetime
    owns: int  # index patterns it decides now


class CredentialOut(BaseModel):
    cluster_id: int
    cluster: str
    kind: str
    name: str
    access: str | None
    via: str
    expires_at: datetime | None
    never_expires: bool


class ProjectDetail(ProjectOut):
    families: list[FamilyOut]
    people: list[MemberOut]
    rules: list[RuleOut]
    credentials: list[CredentialOut]
    events: list[EventOut]


async def _owned(db: AsyncSession, project_id: int) -> list[tuple[EsFamily, Cluster]]:
    rows = await db.execute(
        select(EsFamily, Cluster)
        .join(Cluster, Cluster.id == EsFamily.cluster_id)
        .where(EsFamily.project_id == project_id, EsFamily.deleted_at.is_(None))
        .order_by(EsFamily.store_bytes.desc())
    )
    return [(fam, cluster) for fam, cluster in rows]


@router.get("/projects/{project_id}")
async def project_detail(project_id: int, db: DbSession, user: AnyUser) -> ProjectDetail:
    project = await _visible_project(db, user, project_id)
    owned = await _owned(db, project_id)
    slugs = await project_slugs(db)
    totals, members = await _totals(db)

    people = [
        MemberOut(
            user_id=u.id,
            username=u.username,
            display_name=u.display_name,
            roles=u.roles,
            role=m.role,
            source=m.source,
        )
        for m, u in await db.execute(
            select(ProjectMember, User)
            .join(User, User.id == ProjectMember.user_id)
            .where(ProjectMember.project_id == project_id)
            .order_by(User.username)
        )
    ]
    clusters = {c.id: c.name for c in await db.scalars(select(Cluster))}
    rule_counts = dict(
        (detail, n)
        for detail, n in await db.execute(
            select(EsFamily.owner_detail, func.count())
            .where(
                EsFamily.project_id == project_id,
                EsFamily.owner_source == "rule",
                EsFamily.deleted_at.is_(None),
            )
            .group_by(EsFamily.owner_detail)
        )
    )
    rules = [
        RuleOut(
            id=r.id,
            kind=r.kind,
            pattern=r.pattern,
            cluster_id=r.cluster_id,
            cluster=clusters.get(r.cluster_id) if r.cluster_id else None,
            priority=r.priority,
            note=r.note,
            created_by=r.created_by,
            created_at=r.created_at,
            owns=rule_counts.get(_rule_detail(r), 0),
        )
        for r in await db.scalars(
            select(OwnershipRule).where(OwnershipRule.project_id == project_id).order_by(OwnershipRule.id)
        )
    ]

    names: dict[int, list[str]] = {}
    for fam, _cluster in owned:
        names.setdefault(fam.cluster_id, []).extend([fam.name, fam.pattern])
    pairs = [(fam.cluster_id, fam.key) for fam, _ in owned]
    if pairs:
        for cluster_id, index_name in await db.execute(
            select(EsIndex.cluster_id, EsIndex.name).where(
                EsIndex.deleted_at.is_(None), tuple_(EsIndex.cluster_id, EsIndex.family_key).in_(pairs)
            )
        ):
            names.setdefault(cluster_id, []).append(index_name)
    objects = list(
        await db.scalars(
            select(EsObject).where(
                EsObject.kind.in_(("role", "user", "api_key")), EsObject.deleted_at.is_(None)
            )
        )
    )
    found = ownership.credentials(ownership.ProjectRef.of(project), names, objects)
    credentials = [
        CredentialOut(
            cluster_id=c.cluster_id,
            cluster=clusters.get(c.cluster_id, "?"),
            kind=c.kind,
            name=c.name,
            access=c.access,
            via=c.via,
            expires_at=c.expires_at,
            never_expires=c.never_expires,
        )
        for c in found
    ]
    events: list[EventOut] = []
    if pairs:
        rows = await db.scalars(
            select(ChangeEvent)
            .where(tuple_(ChangeEvent.cluster_id, ChangeEvent.family_key).in_(pairs))
            .order_by(ChangeEvent.id.desc())
            .limit(100)
        )
        envs = {c.id: c.environment.slug for _, c in owned}
        events = [_event_out(e, clusters.get(e.cluster_id, "?"), envs.get(e.cluster_id, "")) for e in rows]

    return ProjectDetail(
        **_out(project, totals.get(project.id), members.get(project.id, 0)).model_dump(),
        families=[family_out(fam, cluster, slugs) for fam, cluster in owned],
        people=people,
        rules=rules,
        credentials=credentials,
        events=events,
    )


@router.get("/projects/{project_id}/metrics")
async def project_metrics(
    project_id: int, request: Request, db: DbSession, user: AnyUser, range: RangeName = "7d"
) -> dict[str, Any]:
    """The project's size, documents and rates over time: the sum of its index patterns."""
    await _visible_project(db, user, project_id)
    entities = [
        {"cluster.id": str(fam.cluster_id), "family.key": fam.key} for fam, _ in await _owned(db, project_id)
    ]
    result: dict[str, Any] = await request.app.state.telemetry.sum_series(
        db, "family-metrics", entities, FAMILY_SERIES, range
    )
    return result


class MemberIn(BaseModel):
    role: Literal["owner", "member"] = "member"


@router.put("/projects/{project_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def put_member(
    project_id: int, user_id: int, body: MemberIn, request: Request, db: DbSession, admin: AdminUser
) -> Response:
    await _project_or_404(db, project_id)
    if await db.get(User, user_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("User not found"))
    member = await db.get(ProjectMember, (project_id, user_id))
    if member is None:
        db.add(ProjectMember(project_id=project_id, user_id=user_id, role=body.role))
    else:
        member.role = body.role
    record(
        db,
        "project.member_set",
        user=admin,
        target_type="project",
        target_id=project_id,
        details={"user_id": user_id, "role": body.role},
        ip=client_ip(request),
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/projects/{project_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(
    project_id: int, user_id: int, request: Request, db: DbSession, admin: AdminUser
) -> Response:
    await db.execute(
        delete(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id)
    )
    record(
        db,
        "project.member_remove",
        user=admin,
        target_type="project",
        target_id=project_id,
        details={"user_id": user_id},
        ip=client_ip(request),
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class RuleIn(BaseModel):
    # pattern: an index name pattern (orders-*); system: every index whose first word is this (orders)
    kind: Literal["pattern", "system"] = "pattern"
    pattern: str = Field(min_length=1, max_length=400, pattern=r"^[^\s,]+$")
    cluster_id: int | None = None  # None: on every cluster of this portal
    priority: int = Field(default=100, ge=0, le=1000)
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("pattern")
    @classmethod
    def _not_everything(cls, value: str) -> str:
        if not value.strip("*"):
            raise ValueError(
                t("A rule for every index would hide the unowned ones; name the pattern, e.g. orders-*")
            )
        return value


def _rule_detail(rule: OwnershipRule) -> str:
    """The reason assign_owners stores for the families a rule decides."""
    return ownership.RuleRef(
        rule.id, rule.project_id, rule.pattern, rule.cluster_id, rule.priority, rule.kind
    ).detail


@router.post("/projects/{project_id}/rules", status_code=status.HTTP_201_CREATED)
async def add_rule(
    project_id: int, body: RuleIn, request: Request, db: DbSession, admin: AdminUser
) -> RuleOut:
    await _project_or_404(db, project_id)
    if body.cluster_id is not None and await db.get(Cluster, body.cluster_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Cluster not found"))
    if body.kind == "system":
        naming = await load_naming(db)
        if "*" in body.pattern or any(c in body.pattern for c in naming.separators):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                t("A system is one word, without * or {separators}", separators=" ".join(naming.separators)),
            )
        same = await db.scalar(
            select(OwnershipRule).where(
                OwnershipRule.kind == "system",
                func.lower(OwnershipRule.pattern) == body.pattern.lower(),
                OwnershipRule.cluster_id.is_(None)
                if body.cluster_id is None
                else OwnershipRule.cluster_id == body.cluster_id,
            )
        )
        if same is not None:
            owner = await db.get(Project, same.project_id)
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                t(
                    "System {system} already belongs to {project}",
                    system=body.pattern,
                    project=owner.name if owner else same.project_id,
                ),
            )
    rule = OwnershipRule(project_id=project_id, created_by=admin.username, **body.model_dump())
    db.add(rule)
    await db.flush()
    await ownership.assign_owners(db)
    record(
        db,
        "project.rule_add",
        user=admin,
        target_type="project",
        target_id=project_id,
        details=body.model_dump(),
        ip=client_ip(request),
    )
    await db.commit()
    await db.refresh(rule)
    owns = await db.scalar(
        select(func.count()).where(
            EsFamily.project_id == project_id,
            EsFamily.owner_detail == _rule_detail(rule),
            EsFamily.deleted_at.is_(None),
        )
    )
    cluster = await db.get(Cluster, rule.cluster_id) if rule.cluster_id else None
    return RuleOut(
        id=rule.id,
        kind=rule.kind,
        pattern=rule.pattern,
        cluster_id=rule.cluster_id,
        cluster=cluster.name if cluster else None,
        priority=rule.priority,
        note=rule.note,
        created_by=rule.created_by,
        created_at=rule.created_at,
        owns=owns or 0,
    )


@router.delete("/projects/{project_id}/rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(
    project_id: int, rule_id: int, request: Request, db: DbSession, admin: AdminUser
) -> Response:
    rule = await db.get(OwnershipRule, rule_id)
    if rule is None or rule.project_id != project_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Rule not found"))
    await db.delete(rule)
    await db.flush()
    await ownership.assign_owners(db)
    record(
        db,
        "project.rule_delete",
        user=admin,
        target_type="project",
        target_id=project_id,
        details={"kind": rule.kind, "pattern": rule.pattern},
        ip=client_ip(request),
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- owners of index patterns
class SuggestionOut(BaseModel):
    project_id: int | None  # null: a project named in _meta that does not exist yet
    project: str
    reasons: list[str]
    score: float


class UnownedFamily(FamilyOut):
    suggestions: list[SuggestionOut]


SAMPLE_MEMBERS = 3


@router.get("/ownership/unowned")
async def unowned(db: DbSession, _: ViewerUser) -> list[UnownedFamily]:
    """Index patterns no project owns, with their most likely owners."""
    rows = list(
        await db.execute(
            select(EsFamily, Cluster)
            .join(Cluster, Cluster.id == EsFamily.cluster_id)
            .where(EsFamily.project_id.is_(None), EsFamily.deleted_at.is_(None), EsFamily.hidden.is_(False))
            .order_by(EsFamily.store_bytes.desc())
        )
    )
    projects = ownership.by_name([ownership.ProjectRef.of(p) for p in await db.scalars(select(Project))])
    roles: dict[int, list[EsObject]] = {}
    for role in await db.scalars(
        select(EsObject).where(EsObject.kind == "role", EsObject.deleted_at.is_(None))
    ):
        roles.setdefault(role.cluster_id, []).append(role)
    members: dict[tuple[int, str], list[str]] = {}
    for cluster_id, key, name in await db.execute(
        select(EsIndex.cluster_id, EsIndex.family_key, EsIndex.name).where(
            EsIndex.deleted_at.is_(None), EsIndex.family_key.is_not(None)
        )
    ):
        if key:
            members.setdefault((cluster_id, key), []).append(name)
    out = []
    for fam, cluster in rows:
        suggestions = ownership.suggest(
            # The members of one pattern are named alike: a few of them say what roles may write there.
            names=[fam.name, fam.pattern, *members.get((fam.cluster_id, fam.key), [])[:SAMPLE_MEMBERS]],
            meta_value=fam.meta_project,
            meta_source=fam.meta_source,
            roles=roles.get(fam.cluster_id, []),
            projects=projects,
        )
        out.append(
            UnownedFamily(
                **family_out(fam, cluster, {}).model_dump(),
                suggestions=[SuggestionOut(**vars(s)) for s in suggestions],
            )
        )
    return out


class OwnerIn(BaseModel):
    project_id: int | None  # null: decide automatically again (_meta, then rules)


class OwnerOut(BaseModel):
    project_id: int | None
    project: str | None
    owner_source: str | None
    owner_detail: str | None


@router.put("/catalog/families/{family_id}/owner")
async def set_owner(
    family_id: int, body: OwnerIn, request: Request, db: DbSession, admin: AdminUser
) -> OwnerOut:
    """Assign an index pattern to a project (this wins over _meta and rules), or let it be decided again."""
    fam = await db.get(EsFamily, family_id)
    if fam is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Index pattern not found"))
    current = await db.get(FamilyAssignment, (fam.cluster_id, fam.key))
    if body.project_id is None:
        if current:
            await db.delete(current)
    else:
        await _project_or_404(db, body.project_id)
        if current:
            current.project_id, current.assigned_by = body.project_id, admin.username
        else:
            db.add(
                FamilyAssignment(
                    cluster_id=fam.cluster_id,
                    family_key=fam.key,
                    project_id=body.project_id,
                    assigned_by=admin.username,
                )
            )
    await db.flush()
    await ownership.assign_owners(db, fam.cluster_id)
    record(
        db,
        "catalog.owner_set",
        user=admin,
        target_type="family",
        target_id=fam.id,
        details={"family": fam.name, "project_id": body.project_id},
        ip=client_ip(request),
    )
    await db.commit()
    await db.refresh(fam)
    slugs = await project_slugs(db)
    return OwnerOut(
        project_id=fam.project_id,
        project=slugs.get(fam.project_id) if fam.project_id else None,
        owner_source=fam.owner_source,
        owner_detail=ownership.detail_out(fam.owner_source, fam.owner_detail),
    )
