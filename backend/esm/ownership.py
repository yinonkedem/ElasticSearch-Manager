"""Who owns each index pattern, and who could.

An index pattern belongs to the project an admin assigned it to; else to the project its _meta names (the
newest index's mapping, its data stream, or its index template); else to the project of the first ownership
rule whose pattern matches. Patterns nobody owns get suggested owners: a project named in _meta that does
not exist yet, security roles that may write to them, and project names inside their own name.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime
from fnmatch import fnmatchcase
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from esm.db.models import EsFamily, EsIndex, EsObject, FamilyAssignment, OwnershipRule, Project
from esm.i18n import N_, t
from esm.reports.naming import Naming, family_systems, load_naming

# _meta keys that name a project, in order. ES Manager's own provisioning writes "project".
META_KEYS = ("project", "team")
WRITE = frozenset({"all", "write", "index", "create", "create_doc", "delete", "manage", "create_index"})
READ = frozenset({"all", "read"})
TOKENS = re.compile(r"[^a-z0-9]+")


def meta_project(meta: Any) -> str | None:
    """The project a _meta (or role/API key metadata) names."""
    if not isinstance(meta, dict):
        return None
    for key in META_KEYS:
        value = meta.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


@dataclass(frozen=True)
class ProjectRef:
    id: int
    slug: str
    names: frozenset[str]  # the slug and the aliases, lowercase

    @classmethod
    def of(cls, project: Project) -> "ProjectRef":
        names = {project.slug.lower(), *(a.lower() for a in project.aliases or [] if a)}
        return cls(project.id, project.slug, frozenset(names))


def by_name(projects: list[ProjectRef]) -> dict[str, ProjectRef]:
    out: dict[str, ProjectRef] = {}
    for project in projects:
        for name in project.names:
            out.setdefault(name, project)
    return out


@dataclass(frozen=True)
class RuleRef:
    id: int
    project_id: int
    pattern: str
    cluster_id: int | None
    priority: int
    kind: str = "pattern"  # pattern: matched against names; system: the first word of the names

    def matches(self, cluster_id: int, names: list[str], systems: set[str] | None = None) -> bool:
        if self.cluster_id is not None and self.cluster_id != cluster_id:
            return False
        if self.kind == "system":
            return self.pattern.lower() in (systems or set())
        return any(fnmatchcase(name, self.pattern) for name in names)

    @property
    def detail(self) -> str:
        """Why a family belongs to the project, as stored (English)."""
        return f"system {self.pattern}" if self.kind == "system" else f"rule {self.pattern}"


def ordered(rules: list[RuleRef]) -> list[RuleRef]:
    """Highest priority first; between equals, the most specific pattern."""
    return sorted(rules, key=lambda r: (-r.priority, -len(r.pattern.replace("*", "")), r.id))


@dataclass(frozen=True)
class Owner:
    project_id: int
    source: str  # assigned | meta | rule
    detail: str


def resolve(
    *,
    cluster_id: int,
    names: list[str],
    meta_value: str | None,
    meta_source: str | None,
    assigned: int | None,
    projects: dict[str, ProjectRef],
    rules: list[RuleRef],
    systems: set[str] | None = None,
) -> Owner | None:
    if assigned is not None:
        return Owner(assigned, "assigned", N_("assigned by an admin"))
    if meta_value and meta_value.lower() in projects:
        return Owner(projects[meta_value.lower()].id, "meta", f"_meta of its {meta_source or 'template'}")
    for rule in rules:
        if rule.matches(cluster_id, names, systems):
            return Owner(rule.project_id, "rule", rule.detail)
    return None


META_SOURCES = (N_("index mapping"), N_("data stream"), N_("index template"), N_("template"))


def detail_out(source: str | None, detail: str | None) -> str | None:
    """Why a family belongs to its project, as stored by assign_owners (English), in the reader's language."""
    if not detail:
        return detail
    if source == "rule" and detail.startswith("rule "):
        return t("rule {pattern}", pattern=detail.removeprefix("rule "))
    if source == "rule" and detail.startswith("system "):
        return t("system {name}", name=detail.removeprefix("system "))
    if source == "meta" and detail.startswith("_meta of its "):
        return t("_meta of its {source}", source=t(detail.removeprefix("_meta of its ")))
    return t(detail) if source == "assigned" else detail


async def assign_owners(db: AsyncSession, cluster_id: int | None = None) -> int:
    """Decide the owner of every current family (of one cluster, or all). Returns how many changed."""
    projects = by_name([ProjectRef.of(p) for p in await db.scalars(select(Project))])
    rules = ordered(
        [
            RuleRef(r.id, r.project_id, r.pattern, r.cluster_id, r.priority, r.kind)
            for r in await db.scalars(select(OwnershipRule))
        ]
    )
    naming: Naming | None = await load_naming(db) if any(r.kind == "system" for r in rules) else None
    assignments = {
        (a.cluster_id, a.family_key): a.project_id for a in await db.scalars(select(FamilyAssignment))
    }
    family_query = select(EsFamily).where(EsFamily.deleted_at.is_(None))
    index_query = select(EsIndex.cluster_id, EsIndex.family_key, EsIndex.name).where(
        EsIndex.deleted_at.is_(None), EsIndex.family_key.is_not(None)
    )
    if cluster_id is not None:
        family_query = family_query.where(EsFamily.cluster_id == cluster_id)
        index_query = index_query.where(EsIndex.cluster_id == cluster_id)
    members: dict[tuple[int, str], list[str]] = {}
    for cid, key, name in await db.execute(index_query):
        if key:
            members.setdefault((cid, key), []).append(name)
    changed = 0
    for fam in await db.scalars(family_query):
        owner = resolve(
            cluster_id=fam.cluster_id,
            names=[fam.name, fam.pattern, *members.get((fam.cluster_id, fam.key), [])],
            meta_value=fam.meta_project,
            meta_source=fam.meta_source,
            assigned=assignments.get((fam.cluster_id, fam.key)),
            projects=projects,
            rules=rules,
            systems=family_systems(fam.name, fam.pattern, fam.kind, naming) if naming else None,
        )
        new = (owner.project_id, owner.source, owner.detail) if owner else (None, None, None)
        if (fam.project_id, fam.owner_source, fam.owner_detail) != new:
            fam.project_id, fam.owner_source, fam.owner_detail = new
            changed += 1
    return changed


# ---------------------------------------------------------------- who may write or read an index pattern
def role_access(role: dict[str, Any], names: list[str]) -> str | None:
    """'write', 'read' or None: what a role may do on any of these names (catch-all * grants are ignored)."""
    best: str | None = None
    for entry in role.get("indices") or []:
        patterns = [p for p in entry.get("names") or [] if isinstance(p, str) and p != "*"]
        if not any(fnmatchcase(name, pattern) for pattern in patterns for name in names):
            continue
        privileges = set(entry.get("privileges") or [])
        if privileges & WRITE:
            return "write"
        if privileges & READ:
            best = "read"
    return best


def is_service_role(row: EsObject) -> bool:
    """Elastic's built-in roles and ES Manager's own accounts do not belong to customer projects."""
    meta = row.body.get("metadata") or {}
    return row.builtin or bool(meta.get("_reserved")) or meta.get("managed_by") == "esm"


def name_project(name: str, projects: dict[str, ProjectRef]) -> ProjectRef | None:
    """The project a role or index name points to: payments_writer -> payments."""
    for token in TOKENS.split(name.lower()):
        if token in projects:
            return projects[token]
    return projects.get(name.lower())


@dataclass
class Suggestion:
    project_id: int | None  # None: the project does not exist yet
    project: str
    reasons: list[str] = field(default_factory=list)
    score: float = 0.0


def suggest(
    *,
    names: list[str],
    meta_value: str | None,
    meta_source: str | None,
    roles: list[EsObject],
    projects: dict[str, ProjectRef],
    limit: int = 3,
) -> list[Suggestion]:
    """Likely owners of an index pattern nobody owns, best first."""
    found: dict[str, Suggestion] = {}

    def add(project: ProjectRef | None, label: str, reason: str, score: float) -> None:
        key = project.slug if project else f"new:{label.lower()}"
        item = found.setdefault(
            key, Suggestion(project.id if project else None, project.slug if project else label)
        )
        item.reasons.append(reason)
        item.score = max(item.score, score) + (0.05 if len(item.reasons) > 1 else 0)

    if meta_value:
        project = projects.get(meta_value.lower())
        if project is None:
            add(
                None,
                meta_value,
                t(
                    'its {value} _meta names project "{meta_value}", not created yet',
                    value=meta_source or "template",
                    meta_value=meta_value,
                ),
                0.9,
            )
    for role in roles:
        if is_service_role(role) or role_access(role.body, names) != "write":
            continue
        named = meta_project(role.body.get("metadata"))
        project = projects.get(named.lower()) if named else name_project(role.name, projects)
        if project:
            add(project, project.slug, t("role {name} may write to it", name=role.name), 0.8)
    tokens = {token for name in names[:3] for token in TOKENS.split(name.lower()) if token}
    for token in sorted(tokens & projects.keys()):
        add(projects[token], token, t('its name contains "{token}"', token=token), 0.5)
    return sorted(found.values(), key=lambda s: (-s.score, s.project))[:limit]


# ---------------------------------------------------------------- a project's credentials
@dataclass
class Credential:
    cluster_id: int
    kind: str  # role | user | api_key
    name: str
    access: str | None  # write | read | None (not known from the definition)
    via: str
    expires_at: datetime | None = None
    never_expires: bool = False


def _expiry(value: Any) -> datetime | None:
    if isinstance(value, int | float):
        return datetime.fromtimestamp(value / 1000).astimezone()
    return None


def credentials(
    project: ProjectRef, owned: dict[int, list[str]], objects: list[EsObject]
) -> list[Credential]:
    """Roles, users and API keys that belong to the project or may use its index patterns, per cluster.

    owned: cluster id -> names of the project's index patterns and indices there."""
    projects = by_name([project])
    out: list[Credential] = []
    granted: dict[tuple[int, str], str | None] = {}  # (cluster, role) -> access
    for row in objects:
        if row.kind != "role" or is_service_role(row):
            continue
        access = role_access(row.body, owned.get(row.cluster_id, []))
        named = meta_project(row.body.get("metadata"))
        mine = (named or "").lower() in project.names or name_project(row.name, projects) is not None
        if access or mine:
            granted[(row.cluster_id, row.name)] = access
            via = t("its metadata names the project") if named and mine else "may use the project's indices"
            out.append(Credential(row.cluster_id, "role", row.name, access, via))
    holders: dict[tuple[int, str], str | None] = {}  # (cluster, user) -> that user's access
    for row in objects:
        if row.kind != "user" or is_service_role(row):
            continue
        roles = [r for r in row.body.get("roles") or [] if (row.cluster_id, r) in granted]
        if roles:
            access = (
                "write"
                if any(granted[(row.cluster_id, r)] == "write" for r in roles)
                else ("read" if any(granted[(row.cluster_id, r)] for r in roles) else None)
            )
            holders[(row.cluster_id, row.name)] = access
            out.append(
                Credential(
                    row.cluster_id, "user", row.name, access, t("role {roles}", roles=", ".join(roles))
                )
            )
    for row in objects:
        if row.kind != "api_key":
            continue
        named = meta_project(row.body.get("metadata"))
        owner = row.body.get("username")
        if (named or "").lower() in project.names:
            via = t("its metadata names the project")
        elif (row.cluster_id, owner) in holders:
            via = t("created by {owner}", owner=owner)
        else:
            continue
        # A key without role descriptors has its creator's access; otherwise what its descriptors grant.
        descriptors = row.body.get("role_descriptors") or {}
        if descriptors:
            grants = [
                role_access(d, owned.get(row.cluster_id, []))
                for d in descriptors.values()
                if isinstance(d, dict)
            ]
            access = "write" if "write" in grants else "read" if "read" in grants else None
        else:
            access = holders.get((row.cluster_id, owner)) if isinstance(owner, str) else None
        expires = _expiry(row.body.get("expiration"))
        out.append(
            Credential(
                row.cluster_id,
                "api_key",
                str(row.body.get("name") or row.name),
                access,
                via,
                expires,
                expires is None,
            )
        )
    return out
