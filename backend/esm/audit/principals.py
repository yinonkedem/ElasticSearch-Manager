"""Which project a user or API key seen in the audit logs belongs to.

In order: an admin's assignment; the API key's or user's metadata (ES Manager's keys name their project);
the roles it had (their metadata, their name: payments_writer, shipping-reader); and roles that role
mappings give to a project's AD groups.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from esm.db.models import AuditPrincipal, EsObject, PrincipalProject, Project
from esm.i18n import t
from esm.ownership import ProjectRef, by_name, meta_project, name_project


@dataclass(frozen=True)
class ProjectLink:
    id: int
    slug: str
    name: str
    source: str  # assigned | metadata | role | directory
    detail: str


def _groups(rules: Any) -> set[str]:
    """Every group a role mapping's rules mention ({"any": [{"field": {"groups": [...]}}]}), lowercase."""
    found: set[str] = set()
    if isinstance(rules, dict):
        for key, value in rules.items():
            if key == "groups":
                found.update(str(v).lower() for v in (value if isinstance(value, list) else [value]))
            else:
                found |= _groups(value)
    elif isinstance(rules, list):
        for value in rules:
            found |= _groups(value)
    return found


def _group_names(groups: Iterable[str]) -> set[str]:
    """DNs and plain names: "CN=Payments Devs,OU=..." matches "payments devs" too."""
    names = set()
    for group in groups:
        lower = group.lower()
        names.add(lower)
        if lower.startswith("cn="):
            names.add(lower[3:].split(",", 1)[0])
    return names


async def projects_of(db: AsyncSession, keys: Iterable[str]) -> dict[str, ProjectLink]:
    keys = sorted(set(keys))
    if not keys:
        return {}
    projects = list(await db.scalars(select(Project)))
    if not projects:
        return {}
    refs = by_name([ProjectRef.of(p) for p in projects])
    by_id = {p.id: p for p in projects}

    def link(slug_or_id: str | int | None, source: str, detail: str) -> ProjectLink | None:
        project = by_id.get(slug_or_id) if isinstance(slug_or_id, int) else None
        if project is None and isinstance(slug_or_id, str):
            ref = refs.get(slug_or_id.lower())
            project = by_id.get(ref.id) if ref else None
        return ProjectLink(project.id, project.slug, project.name, source, detail) if project else None

    out: dict[str, ProjectLink] = {}
    for assigned in await db.scalars(select(PrincipalProject).where(PrincipalProject.key.in_(keys))):
        by = assigned.assigned_by or t("an admin")
        if found := link(assigned.project_id, "assigned", t("assigned by {user}", user=by)):
            out[assigned.key] = found

    key_ids = {k.removeprefix("apikey:"): k for k in keys if k.startswith("apikey:") and k not in out}
    user_names = {k.removeprefix("user:"): k for k in keys if k.startswith("user:") and k not in out}
    objects = list(
        await db.scalars(
            select(EsObject).where(
                EsObject.deleted_at.is_(None),
                (
                    (EsObject.kind == "api_key") & EsObject.name.in_(list(key_ids))
                    | (EsObject.kind == "user") & EsObject.name.in_(list(user_names))
                    | EsObject.kind.in_(("role", "role_mapping"))
                ),
            )
        )
    )
    for row in objects:
        key = key_ids.get(row.name) if row.kind == "api_key" else user_names.get(row.name)
        if row.kind in ("api_key", "user") and key and key not in out:
            named = meta_project(row.body.get("metadata"))
            if named and (found := link(named, "metadata", t("its metadata names {project}", project=named))):
                out[key] = found

    # Roles -> project: their metadata or their name, then roles that AD groups of a project are mapped to.
    role_project: dict[str, ProjectLink] = {}
    for row in objects:
        if row.kind != "role" or row.name in role_project:
            continue
        named = meta_project(row.body.get("metadata"))
        if named and (found := link(named, "role", t("role {role}", role=row.name))):
            role_project[row.name] = found
        elif not row.builtin and not (row.body.get("metadata") or {}).get("_reserved"):
            ref = name_project(row.name, refs)
            if ref and (found := link(ref.id, "role", t("role {role}", role=row.name))):
                role_project[row.name] = found
    project_groups = [(p, _group_names(p.directory_groups or [])) for p in projects if p.directory_groups]
    for row in objects:
        if row.kind != "role_mapping" or not project_groups:
            continue
        mapped = _group_names(_groups(row.body.get("rules")))
        for project, groups in project_groups:
            if mapped & groups:
                for role in row.body.get("roles") or []:
                    detail = t("role {role}, which AD group mapping {name} gives", role=role, name=row.name)
                    role_project.setdefault(
                        role, ProjectLink(project.id, project.slug, project.name, "directory", detail)
                    )

    pending = [k for k in keys if k not in out]
    if pending and role_project:
        rows = await db.execute(
            select(AuditPrincipal.key, AuditPrincipal.roles).where(AuditPrincipal.key.in_(pending))
        )
        roles: dict[str, list[str]] = {}
        for key, held in rows:
            roles.setdefault(key, []).extend(held or [])
        for key in pending:
            # An API key acts with its own descriptors, not its owner's roles: only a user's roles count.
            if not key.startswith("user:"):
                continue
            for role in sorted(set(roles.get(key, []))):
                if role in role_project:
                    out[key] = role_project[role]
                    break
    return out
