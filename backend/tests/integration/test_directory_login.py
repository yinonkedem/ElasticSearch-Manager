"""Signing in with Active Directory: roles and projects from groups, local accounts first, AD outages."""

from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from esm.api.routers import admin_directory, auth
from esm.auth import directory
from esm.db.models import ProjectMember, User
from tests.conftest import Login, MakeUser

BASE = "DC=example,DC=local"
GROUPS = {
    "dba": f"CN=ES-DBA,OU=Groups,{BASE}",
    "payments": f"CN=ES-Payments,OU=Groups,{BASE}",
    "orders": f"CN=ES-Orders,OU=Groups,{BASE}",
}


class FakeDirectory:
    """Stands in for directory.authenticate: users, their passwords and groups."""

    def __init__(self) -> None:
        self.users: dict[str, tuple[str, list[str]]] = {"dana": ("dana-pass", ["payments"])}
        self.down = False
        self.calls: list[str] = []

    def __call__(
        self, settings: Any, service_password: str, username: str, password: str, connect: Any
    ) -> Any:
        self.calls.append(username)
        if self.down:
            raise directory.DirectoryError("The directory could not be used: connection refused")
        known = self.users.get(username)
        if known is None or known[0] != password:
            return None
        return directory.DirectoryUser(
            dn=f"CN={username},OU=People,{BASE}",
            username=username,
            display_name=username.title(),
            email=f"{username}@example.local",
            groups=[(GROUPS[g], directory.group_name(GROUPS[g])) for g in known[1]],
        )


@pytest.fixture
def ad(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeDirectory]:
    fake = FakeDirectory()
    monkeypatch.setattr(auth.directory, "authenticate", fake)
    yield fake


async def setup_directory(client: httpx.AsyncClient, make_user: MakeUser, login: Login) -> dict[str, str]:
    await make_user("admin1")
    headers = {"X-CSRF-Token": await login("admin1")}
    saved = await client.put(
        "/api/admin/directory",
        headers=headers,
        json={
            "enabled": True,
            "urls": ["ldaps://dc01.example.local:636"],
            "bind_dn": f"CN=svc-esm,OU=Service,{BASE}",
            "bind_password": "svc-pass",
            "user_base": BASE,
            "role_mappings": [{"group": "ES-DBA", "role": "admin"}],
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["has_password"] is True and "bind_password" not in saved.json()
    payments = await client.post(
        "/api/projects",
        headers=headers,
        json={"slug": "payments", "name": "Payments", "directory_groups": ["ES-Payments"]},
    )
    assert payments.status_code == 201, payments.text
    return headers


async def sign_in(client: httpx.AsyncClient, username: str, password: str) -> httpx.Response:
    return await client.post("/api/auth/login", json={"username": username, "password": password})


async def test_groups_give_roles_and_projects(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login, ad: FakeDirectory
) -> None:
    headers = await setup_directory(client, make_user, login)
    assert (await client.get("/api/portal")).json()["directory_sign_in"] is True
    orders = await client.post("/api/projects", headers=headers, json={"slug": "orders", "name": "Orders"})

    signed_in = await sign_in(client, "Dana", "dana-pass")  # names are case-insensitive
    assert signed_in.status_code == 200, signed_in.text
    assert signed_in.json()["user"]["roles"] == ["developer"]
    assert [p["slug"] for p in (await client.get("/api/me/projects")).json()] == ["payments"]
    async with app.state.sessionmaker() as db:
        dana = await db.scalar(select(User).where(User.username == "dana"))
        assert dana is not None and (dana.source, dana.password_hash, dana.email) == (
            "ldap",
            None,
            "dana@example.local",
        )
        dana_id = dana.id

    # An admin also adds Dana to orders by hand: that membership is the admin's, AD leaves it alone.
    await login("admin1")
    await client.put(
        f"/api/projects/{orders.json()['id']}/members/{dana_id}",
        headers=headers | {"X-CSRF-Token": await login("admin1")},
        json={"role": "member"},
    )

    # Dana moves to the DBA team in AD: admin from the next sign-in, and out of payments.
    ad.users["dana"] = ("dana-pass", ["dba"])
    again = await sign_in(client, "dana", "dana-pass")
    assert again.json()["user"]["roles"] == ["admin"]
    async with app.state.sessionmaker() as db:
        sources = {
            (m.project_id, m.source)
            for m in await db.scalars(select(ProjectMember).where(ProjectMember.user_id == dana_id))
        }
    assert sources == {(orders.json()["id"], "manual")}


async def test_no_mapped_group_no_access(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login, ad: FakeDirectory
) -> None:
    await setup_directory(client, make_user, login)
    assert (await sign_in(client, "dana", "dana-pass")).status_code == 200
    ad.users["dana"] = ("dana-pass", [])  # removed from every group
    denied = await sign_in(client, "dana", "dana-pass")
    assert denied.status_code == 403 and "not in an AD group" in denied.text
    async with app.state.sessionmaker() as db:
        dana = await db.scalar(select(User).where(User.username == "dana"))
        assert dana is not None and dana.roles == []
        assert not list(await db.scalars(select(ProjectMember).where(ProjectMember.user_id == dana.id)))
    assert (await client.get("/api/me/projects")).status_code == 401  # the earlier session is gone


async def test_local_accounts_first_and_failures(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login, ad: FakeDirectory
) -> None:
    await setup_directory(client, make_user, login)
    ad.users["admin1"] = ("ad-password", ["dba"])  # an AD account with a local account's name
    assert (await sign_in(client, "admin1", "ad-password")).status_code == 401  # never the AD one
    assert "admin1" not in ad.calls

    assert (await sign_in(client, "dana", "wrong")).status_code == 401
    ad.down = True
    down = await sign_in(client, "dana", "dana-pass")
    assert down.status_code == 503 and "local account" in down.text
    async with app.state.sessionmaker() as db:
        from esm.db.models import PortalAudit

        actions = [a.action for a in await db.scalars(select(PortalAudit).order_by(PortalAudit.id))]
    assert (
        actions.count("auth.login_failed") == 2
    )  # the local mismatch and the wrong password, not the outage
    assert "auth.directory_error" in actions


async def test_directory_test_shows_what_a_user_would_get(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = await setup_directory(client, make_user, login)

    def fake_test(
        config: Any, password: str, username: str | None, user_password: str | None, ca: Any
    ) -> dict[str, Any]:
        assert password == "svc-pass"  # the stored one, decrypted
        return {
            "steps": [
                admin_directory.Step(name="Connect over LDAPS and sign in with the service account", ok=True)
            ],
            "user": {"dn": f"CN=dana,{BASE}", "username": "dana", "display_name": "Dana", "email": None},
            "groups": [{"dn": GROUPS["payments"], "name": "ES-Payments"}],
            "user_groups": [(GROUPS["payments"], "ES-Payments")],
        }

    monkeypatch.setattr(admin_directory, "_test", fake_test)
    settings = (await client.get("/api/admin/directory")).json()
    result = await client.post(
        "/api/admin/directory/test", headers=headers, json={"settings": settings, "username": "dana"}
    )
    body = result.json()
    assert result.status_code == 200 and body["ok"] is True
    assert (body["roles"], body["projects"]) == (["developer"], ["payments"])
    assert body["steps"][-1]["detail"] == "roles developer; projects payments"
