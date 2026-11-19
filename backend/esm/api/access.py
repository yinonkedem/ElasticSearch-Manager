"""What a signed-in user may see: admins and viewers see everything; developers see their projects."""

from fastapi import HTTPException, status
from sqlalchemy import exists, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from esm.auth.rbac import VIEWER, has_any_role
from esm.db.models import EsFamily, EsIndex, FamilyMappingVersion, ProjectMember, User
from esm.i18n import t


def sees_everything(user: User) -> bool:
    return has_any_role(user.roles, (VIEWER,))


async def member_projects(db: AsyncSession, user: User) -> set[int]:
    return set(await db.scalars(select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)))


async def can_view_project(db: AsyncSession, user: User, project_id: int) -> bool:
    return sees_everything(user) or project_id in await member_projects(db, user)


async def can_view_family(db: AsyncSession, user: User, family: EsFamily) -> bool:
    if sees_everything(user):
        return True
    return family.project_id is not None and family.project_id in await member_projects(db, user)


async def can_view_mapping(db: AsyncSession, user: User, digest: str) -> bool:
    """A stored mapping is visible to developers when it belongs to one of their projects' index patterns."""
    if sees_everything(user):
        return True
    projects = await member_projects(db, user)
    if not projects:
        return False
    mine = select(EsFamily.cluster_id, EsFamily.key).where(EsFamily.project_id.in_(projects))
    in_use = exists(
        select(EsIndex.uuid).where(
            EsIndex.mapping_hash == digest,
            EsIndex.deleted_at.is_(None),
            tuple_(EsIndex.cluster_id, EsIndex.family_key).in_(mine),
        )
    )
    in_history = exists(
        select(FamilyMappingVersion.hash).where(
            FamilyMappingVersion.hash == digest,
            tuple_(FamilyMappingVersion.cluster_id, FamilyMappingVersion.family_key).in_(mine),
        )
    )
    return bool(await db.scalar(select(or_(in_use, in_history))))


async def ensure_family_visible(db: AsyncSession, user: User, family: EsFamily) -> None:
    if not await can_view_family(db, user, family):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, t("This index pattern belongs to a project you are not in")
        )
