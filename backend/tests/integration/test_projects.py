"""Projects and ownership on real captured answers: _meta, rules and assignments decide owners, unowned
index patterns get suggestions, and developers see only their own projects."""

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from esm.db.models import User
from tests.conftest import Login, MakeUser
from tests.integration.test_catalog_deep import baseline, family


async def create(client: httpx.AsyncClient, headers: dict[str, str], slug: str, **fields: object) -> int:
    response = await client.post(
        "/api/projects", json={"slug": slug, "name": slug.title(), **fields}, headers=headers
    )
    assert response.status_code == 201, response.text
    project_id: int = response.json()["id"]
    return project_id


async def test_owners_come_from_meta_rules_and_assignments(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, headers = await baseline(app, client, make_user, login)
    payments = await family(client, cluster_id, "logs-payments.api-prod")
    assert (payments["project"], payments["meta_project"]) == (
        None,
        "payments",
    )  # named in _meta, no project yet

    # Unowned patterns, with who probably owns them.
    unowned = {f["name"]: f for f in (await client.get("/api/ownership/unowned")).json()}
    first = unowned["logs-payments.api-prod"]["suggestions"][0]
    assert (first["project_id"], first["project"]) == (None, "payments")
    assert "not created yet" in first["reasons"][0]

    # Creating the project claims it through _meta; a rule claims the legacy dailies.
    payments_id = await create(client, headers, "payments", team="Payments", criticality="critical")
    legacy_id = await create(client, headers, "legacy-jobs", aliases=["legacy"])
    rule = await client.post(
        f"/api/projects/{legacy_id}/rules", json={"pattern": "app-legacy-*"}, headers=headers
    )
    assert rule.status_code == 201 and rule.json()["owns"] == 1
    payments = await family(client, cluster_id, "logs-payments.api-prod")
    legacy = await family(client, cluster_id, "app-legacy-*")
    assert (payments["project"], payments["owner_source"]) == ("payments", "meta")
    assert payments["owner_detail"].startswith("_meta of its")
    assert (legacy["project"], legacy["owner_source"], legacy["owner_detail"]) == (
        "legacy-jobs",
        "rule",
        "rule app-legacy-*",
    )
    assert "app-legacy-*" not in {f["name"] for f in (await client.get("/api/ownership/unowned")).json()}

    # An admin's assignment wins over _meta; clearing it lets _meta decide again.
    owner_url = f"/api/catalog/families/{payments['id']}/owner"
    assigned = await client.put(owner_url, json={"project_id": legacy_id}, headers=headers)
    assert assigned.json() == {
        "project_id": legacy_id,
        "project": "legacy-jobs",
        "owner_source": "assigned",
        "owner_detail": "assigned by an admin",
    }
    cleared = await client.put(owner_url, json={"project_id": None}, headers=headers)
    assert (cleared.json()["project"], cleared.json()["owner_source"]) == ("payments", "meta")

    owned = (await client.get(f"/api/catalog/families?project_id={payments_id}")).json()
    assert [f["name"] for f in owned] == ["logs-payments.api-prod"]
    assert "logs-payments.api-prod" not in {
        f["name"] for f in (await client.get("/api/catalog/families?unowned=true")).json()
    }

    # Deleting a project leaves its patterns unowned again.
    assert (await client.delete(f"/api/projects/{legacy_id}", headers=headers)).status_code == 204
    assert (await family(client, cluster_id, "app-legacy-*"))["project"] is None


async def test_project_page_shows_patterns_credentials_and_activity(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    _cluster_id, headers = await baseline(app, client, make_user, login)
    payments_id = await create(
        client,
        headers,
        "payments",
        contacts=[{"role": "lead", "name": "Dana", "email": "dana@example.local"}],
    )
    detail = (await client.get(f"/api/projects/{payments_id}")).json()
    assert [f["name"] for f in detail["families"]] == ["logs-payments.api-prod"]
    assert detail["patterns"] == 1 and detail["store_bytes"] > 0 and detail["indices"] >= 1
    assert detail["contacts"] == [{"role": "lead", "name": "Dana", "email": "dana@example.local"}]
    access = {(c["kind"], c["name"]): c["access"] for c in detail["credentials"]}
    assert access[("role", "payments_writer")] == "write" and access[("role", "payments_reader")] == "read"
    assert access[("user", "dev-alice")] == "write"
    assert ("api_key", "payments-ingest") in access
    assert ("role", "esm_monitor") not in access  # ES Manager's own account is not the project's
    metrics = (await client.get(f"/api/projects/{payments_id}/metrics")).json()
    assert metrics == {"configured": False}  # no telemetry store in the tests


async def test_developers_see_only_their_projects(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, headers = await baseline(app, client, make_user, login)
    payments_id = await create(client, headers, "payments")
    other_id = await create(client, headers, "catalog")
    payments = await family(client, cluster_id, "logs-payments.api-prod")
    legacy = await family(client, cluster_id, "app-legacy-*")
    await make_user("alice", roles=("developer",))
    async with app.state.sessionmaker() as db:
        alice = await db.scalar(select(User).where(User.username == "alice"))
        assert alice is not None
        alice_id = alice.id
    member = await client.put(
        f"/api/projects/{payments_id}/members/{alice_id}", json={"role": "member"}, headers=headers
    )
    assert member.status_code == 204
    legacy_mapping = (await client.get(f"/api/catalog/families/{legacy['id']}")).json()["newest_mapping"]

    await login("alice")
    assert [p["slug"] for p in (await client.get("/api/projects")).json()] == ["payments"]
    assert [p["slug"] for p in (await client.get("/api/me/projects")).json()] == ["payments"]
    assert (await client.get(f"/api/projects/{payments_id}")).status_code == 200
    assert (await client.get(f"/api/projects/{other_id}")).status_code == 403
    detail = await client.get(f"/api/catalog/families/{payments['id']}")
    assert detail.status_code == 200
    assert (await client.get(f"/api/catalog/families/{payments['id']}/history")).status_code == 200
    mapping = detail.json()["newest_mapping"]
    assert (await client.get(f"/api/catalog/mappings/{mapping}")).status_code == 200
    assert (await client.get(f"/api/catalog/families/{legacy['id']}")).status_code == 403
    assert (await client.get(f"/api/catalog/mappings/{legacy_mapping}")).status_code == 404  # not hers
    assert (await client.get("/api/catalog/families")).status_code == 403  # the whole catalog is for viewers
    assert (await client.get("/api/ownership/unowned")).status_code == 403
    assert (
        await client.post(
            "/api/projects",
            json={"slug": "mine", "name": "Mine"},
            headers={"X-CSRF-Token": await login("alice")},
        )
    ).status_code == 403


async def test_rules_are_validated(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    _cluster_id, headers = await baseline(app, client, make_user, login)
    project_id = await create(client, headers, "orders")
    everything = await client.post(
        f"/api/projects/{project_id}/rules", json={"pattern": "*"}, headers=headers
    )
    assert everything.status_code == 422 and "every index" in everything.text
    spaces = await client.post(f"/api/projects/{project_id}/rules", json={"pattern": "a b"}, headers=headers)
    assert spaces.status_code == 422
    duplicate = await client.post("/api/projects", json={"slug": "orders", "name": "Again"}, headers=headers)
    assert duplicate.status_code == 409
    bad_alias = await client.post(
        "/api/projects", json={"slug": "x", "name": "X", "aliases": ["Has Space"]}, headers=headers
    )
    assert bad_alias.status_code == 422
