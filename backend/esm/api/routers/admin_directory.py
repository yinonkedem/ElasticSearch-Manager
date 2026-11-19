"""Admin: sign-in with Active Directory over LDAPS, and which groups grant which portal roles."""

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from esm.api.deps import AdminUser, AppSettings, DbSession, RequesterUser, client_ip
from esm.auth import directory, directory_config
from esm.auth.directory import DirectoryError, DirectorySettings
from esm.clusters import secret_box
from esm.config import Settings
from esm.crypto import MasterKeyMissing
from esm.db.models import Project
from esm.i18n import t
from esm.portal_audit import record

router = APIRouter(prefix="/api/admin/directory", tags=["admin"])
# For everyone who may file a request: searching AD groups (read-only).
public_router = APIRouter(prefix="/api/directory", tags=["directory"])


class DirectoryIn(DirectorySettings):
    bind_password: str | None = Field(default=None, max_length=1024)  # empty: keep the stored one


class DirectoryOut(DirectorySettings):
    has_password: bool


@router.get("")
async def get_directory(db: DbSession, _: AdminUser) -> DirectoryOut:
    config, encrypted = await directory_config.load(db)
    return DirectoryOut(**config.model_dump(), has_password=encrypted is not None)


async def _service_password(db: DbSession, settings: Settings, given: str | None) -> str:
    if given:
        return given
    _, encrypted = await directory_config.load(db)
    if not encrypted:
        return ""
    try:
        return str(secret_box(settings).decrypt(encrypted).get("password", ""))
    except MasterKeyMissing as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


@router.put("")
async def put_directory(
    body: DirectoryIn, request: Request, db: DbSession, admin: AdminUser, settings: AppSettings
) -> DirectoryOut:
    if body.enabled and not (body.urls and body.bind_dn and body.user_base):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            t("Enter the LDAPS address, the service account and the user base"),
        )
    _, encrypted = await directory_config.load(db)
    if body.bind_password:
        try:
            encrypted = secret_box(settings).encrypt({"password": body.bind_password})
        except MasterKeyMissing as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    config = DirectorySettings.model_validate(body.model_dump(exclude={"bind_password"}))
    await directory_config.save(db, config, encrypted)
    record(
        db,
        "directory.update",
        user=admin,
        target_type="directory",
        details={"enabled": config.enabled, "urls": config.urls, "mappings": len(config.role_mappings)},
        ip=client_ip(request),
    )
    await db.commit()
    return DirectoryOut(**config.model_dump(), has_password=encrypted is not None)


class TestIn(BaseModel):
    settings: DirectoryIn
    username: str | None = Field(default=None, max_length=256)
    password: str | None = Field(default=None, max_length=1024)  # checked by binding; never stored


class Step(BaseModel):
    name: str
    ok: bool
    detail: str | None = None


class TestOut(BaseModel):
    ok: bool
    steps: list[Step]
    user: dict[str, Any] | None = None
    groups: list[dict[str, str]] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)


def _test(
    config: DirectorySettings,
    service_password: str,
    username: str | None,
    password: str | None,
    ca_bundle: Any,
) -> dict[str, Any]:
    steps: list[Step] = []
    out: dict[str, Any] = {"steps": steps}
    try:
        connect = directory.connector(config, ca_bundle)
        service = connect(config.bind_dn, service_password)
        bound = service.bind()
        steps.append(
            Step(
                name=t("Connect over LDAPS and sign in with the service account"),
                ok=bool(bound),
                detail=None if bound else str((service.result or {}).get("description") or t("no answer")),
            )
        )
        if not bound or not username:
            return out
        user = directory.find_user(service, config, username)
        steps.append(
            Step(
                name=t("Find the user {username}", username=username),
                ok=user is not None,
                detail=user.dn if user else t("not found, or more than one match"),
            )
        )
        if user is None:
            return out
        out["user"] = {
            "dn": user.dn,
            "username": user.username,
            "display_name": user.display_name,
            "email": user.email,
        }
        if password:
            own = connect(user.dn, password)
            ok = bool(own.bind())
            steps.append(Step(name=t("Check the user's password"), ok=ok, detail=None if ok else "rejected"))
            own.unbind()
        user.groups = directory.user_groups(service, config, user)
        steps.append(Step(name=t("Read the user's groups"), ok=True, detail=f"{len(user.groups)} group(s)"))
        out["groups"] = [{"dn": dn, "name": name} for dn, name in user.groups]
        out["user_groups"] = user.groups
        service.unbind()
    except Exception as exc:  # report every failure as a failed step, never as a server error
        steps.append(Step(name=t("Connect over LDAPS"), ok=False, detail=directory.describe(exc)))
    return out


@router.post("/test")
async def test_directory(
    body: TestIn, request: Request, db: DbSession, admin: AdminUser, settings: AppSettings
) -> TestOut:
    """Try the settings (saved or not) step by step; with a user, show their groups and what they get."""
    config = DirectorySettings.model_validate(body.settings.model_dump(exclude={"bind_password"}))
    if not config.urls:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, t("Enter at least one ldaps:// address"))
    service_password = await _service_password(db, settings, body.settings.bind_password)
    result = await asyncio.to_thread(
        _test, config, service_password, body.username, body.password, settings.ca_bundle
    )
    steps: list[Step] = result["steps"]
    roles: list[str] = []
    projects: list[str] = []
    if "user_groups" in result:
        groups = result["user_groups"]
        rows = list(await db.scalars(select(Project).where(Project.directory_groups != [])))
        access = directory.access_for(groups, config.role_mappings, {p.id: p.directory_groups for p in rows})
        roles = access.roles
        projects = sorted(p.slug for p in rows if p.id in access.project_ids)
        steps.append(
            Step(
                name=t("Portal access from the groups"),
                ok=bool(roles),
                detail=(
                    f"roles {', '.join(roles)}" + (f"; projects {', '.join(projects)}" if projects else "")
                )
                if roles
                else t("no mapped group: this user could not sign in"),
            )
        )
    record(
        db,
        "directory.test",
        user=admin,
        target_type="directory",
        details={"username": body.username},
        ip=client_ip(request),
    )
    await db.commit()
    return TestOut(
        ok=all(s.ok for s in steps),
        steps=steps,
        user=result.get("user"),
        groups=result.get("groups", []),
        roles=roles,
        projects=projects,
    )


class GroupOut(BaseModel):
    dn: str
    name: str


@router.get("/groups")
async def search_groups(
    db: DbSession, _: AdminUser, settings: AppSettings, q: str = Query(min_length=2, max_length=100)
) -> list[GroupOut]:
    """Groups whose name contains q, to pick them for roles and projects."""
    return await _search_groups(db, settings, q)


@public_router.get("/groups")
async def search_groups_for_requests(
    db: DbSession, _: RequesterUser, settings: AppSettings, q: str = Query(min_length=2, max_length=100)
) -> list[GroupOut]:
    """The same search for teams filling in a request (group names are visible to every domain user)."""
    return await _search_groups(db, settings, q)


async def _search_groups(db: DbSession, settings: Settings, q: str) -> list[GroupOut]:
    config, _encrypted = await directory_config.load(db)
    if not config.urls:
        raise HTTPException(status.HTTP_409_CONFLICT, t("Set up the directory first"))
    password = await _service_password(db, settings, None)
    try:
        found = await asyncio.to_thread(
            directory.search_groups, config, password, q, directory.connector(config, settings.ca_bundle)
        )
    except DirectoryError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
    return [GroupOut(dn=dn, name=name) for dn, name in found]
