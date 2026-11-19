"""Automations end to end: the built-in "AD group like an existing role" copies a role for other index
patterns and maps an AD group to it. A dry run reads with the portal's account; the apply uses an account
typed for that run, which is never stored; a run is recorded and audited."""

import json

import httpx
import respx
from fastapi import FastAPI
from sqlalchemy import select

from esm.db.models import AutomationRun, PortalAudit
from tests.conftest import Login, MakeUser
from tests.integration.test_catalog_deep import baseline
from tests.integration.test_requests import ADMIN_ACCOUNT, HOSTS, FakeCluster

READERS = {
    "cluster": ["monitor"],
    "indices": [{"names": ["sales-*"], "privileges": ["read", "view_index_metadata"]}],
    "applications": [
        {"application": "kibana-.kibana", "privileges": ["feature_discover.read"], "resources": ["*"]}
    ],
    "run_as": [],
    "metadata": {},
    "transient_metadata": {"enabled": True},
}
VALUES = {
    "source": "sales-readers",
    "role": "orders-readers",
    "patterns": "orders-*, orders-archive-*",
    "group": "CN=ES-Orders-Read,OU=Groups,DC=example,DC=local",
}


async def test_access_for_an_ad_group_like_an_existing_role(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, admin = await baseline(app, client, make_user, login)
    listed = {a["slug"]: a for a in (await client.get("/api/automations")).json()}
    assert {"ad-group-like-role", "ad-group-read-only", "s3-repository", "ilm-delete-after"} <= set(listed)
    run = {"cluster_id": cluster_id, "values": VALUES}

    fake = FakeCluster()
    fake.objects["/_security/role/sales-readers"] = READERS
    with respx.mock(assert_all_called=False) as mock:
        mock.route(url__regex=HOSTS).mock(side_effect=fake)
        bad = await client.post(
            "/api/automations/ad-group-like-role/check",
            json={**run, "values": {**VALUES, "patterns": "Orders*"}},
            headers=admin,
        )
        assert bad.status_code == 422 and set(bad.json()["detail"]["fields"]) == {"patterns"}

        checked = await client.post("/api/automations/ad-group-like-role/check", json=run, headers=admin)
        assert checked.status_code == 200, checked.text
        steps = checked.json()["steps"]
        assert [(s["method"], s["path"], s["action"]) for s in steps] == [
            ("PUT", "_security/role/orders-readers", "create"),
            ("PUT", "_security/role_mapping/orders-readers", "create"),
        ]
        assert steps[0]["body"]["indices"] == [
            {"names": ["orders-*", "orders-archive-*"], "privileges": ["read", "view_index_metadata"]}
        ]
        assert steps[0]["body"]["applications"] == READERS["applications"]
        assert steps[1]["body"]["rules"] == {"field": {"groups": VALUES["group"]}}
        assert steps[1]["title"] == f"Role mapping: {VALUES['group']} gets orders-readers"
        assert fake.writes == []  # a dry run only reads

        # The portal's own account may not write: the run stops at the first step and says why.
        wrong = {**run, "account": {"username": "esm-monitor", "password": "secret-pass"}}
        failed = (
            await client.post("/api/automations/ad-group-like-role/apply", json=wrong, headers=admin)
        ).json()
        assert failed["status"] == "failed" and [s["result"] for s in failed["steps"]] == ["failed", None]

        account = {"username": ADMIN_ACCOUNT[0], "password": ADMIN_ACCOUNT[1]}
        applied = await client.post(
            "/api/automations/ad-group-like-role/apply", json={**run, "account": account}, headers=admin
        )
        assert applied.status_code == 200, applied.text
        assert applied.json()["status"] == "applied"
        assert fake.writes == [
            "PUT /_security/role/orders-readers",
            "PUT /_security/role_mapping/orders-readers",
        ]
        assert fake.objects["/_security/role/orders-readers"]["metadata"]["copied_from"] == "sales-readers"

        again = (
            await client.post("/api/automations/ad-group-like-role/check", json=run, headers=admin)
        ).json()
        assert [s["action"] for s in again["steps"]] == ["unchanged", "unchanged"]

        # The script is English for Kibana, whatever the reader's language.
        script = await client.post(
            "/api/automations/ad-group-like-role/script", json=run, headers={**admin, "Accept-Language": "he"}
        )
        content = script.json()["content"]
        assert "PUT _security/role/orders-readers" in content and "# 2. Role mapping: CN=" in content
        hebrew = await client.post(
            "/api/automations/ad-group-like-role/check", json=run, headers={**admin, "Accept-Language": "he"}
        )
        assert "⁨orders-readers⁩" in hebrew.json()["steps"][1]["title"]

    history = (await client.get("/api/automations/runs?automation=ad-group-like-role")).json()
    assert [r["status"] for r in history] == ["applied", "failed"] and history[0]["account"] == ADMIN_ACCOUNT[
        0
    ]
    async with app.state.sessionmaker() as db:
        runs = (await db.scalars(select(AutomationRun))).all()
        audits = (await db.scalars(select(PortalAudit).where(PortalAudit.action == "automation.apply"))).all()
    stored = json.dumps([r.results for r in runs] + [a.details for a in audits])
    assert ADMIN_ACCOUNT[1] not in stored and "secret-pass" not in stored
    assert audits[-1].details["values"]["role"] == "orders-readers"


async def test_admins_make_their_own_automations(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    _, admin = await baseline(app, client, make_user, login)
    template = {
        "name": "Writer role",
        "fields": [
            {"key": "name", "label": "Name", "kind": "name"},
            {"key": "patterns", "label": "Patterns", "kind": "patterns"},
        ],
        "steps": [
            {
                "title": "Role {{name}}",
                "path": "_security/role/{{name}}",
                "body": {"indices": [{"names": ["{{patterns}}"], "privileges": ["create_doc"]}]},
            }
        ],
    }
    wrong = {**template, "steps": [{**template["steps"][0], "path": "_security/role/{{nmae}}"}]}
    refused = await client.post("/api/automations", json=wrong, headers=admin)
    assert refused.status_code == 422 and "{{nmae}}" in refused.json()["detail"]
    created = await client.post("/api/automations", json=template, headers=admin)
    assert created.status_code == 201, created.text
    slug = created.json()["slug"]
    assert slug == "writer-role"
    changed = await client.put(
        f"/api/automations/{slug}", json={**template, "name": "Writers"}, headers=admin
    )
    assert changed.json()["name"] == "Writers"

    # Built-in ones are copied, not changed; the copy can be changed.
    assert (
        await client.put("/api/automations/s3-repository", json=template, headers=admin)
    ).status_code == 409
    copy = await client.post("/api/automations/s3-repository/copy", headers=admin)
    assert copy.status_code == 201 and copy.json()["name"] == "Snapshot repository on S3 (copy)"
    assert (await client.delete(f"/api/automations/{copy.json()['slug']}", headers=admin)).status_code == 204

    await make_user("dana", roles=("developer",))
    await login("dana")
    assert (await client.get("/api/automations")).status_code == 403


async def test_a_secret_goes_to_elasticsearch_and_nowhere_else(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, admin = await baseline(app, client, make_user, login)
    template = {
        "name": "Native user",
        "fields": [
            {"key": "name", "label": "User", "kind": "name"},
            {"key": "password", "label": "Password", "kind": "secret"},
        ],
        "steps": [
            {
                "title": "User {{name}}",
                "path": "_security/user/{{name}}",
                "body": {"password": "{{password}}", "roles": ["viewer"]},
            }
        ],
    }
    slug = (await client.post("/api/automations", json=template, headers=admin)).json()["slug"]
    password = "Very-s3cret-pass"
    run = {"cluster_id": cluster_id, "values": {"name": "dana", "password": password}}
    fake = FakeCluster()
    with respx.mock(assert_all_called=False) as mock:
        mock.route(url__regex=HOSTS).mock(side_effect=fake)
        checked = (await client.post(f"/api/automations/{slug}/check", json=run, headers=admin)).json()
        assert checked["steps"][0]["body"]["password"] == "********"
        account = {"username": ADMIN_ACCOUNT[0], "password": ADMIN_ACCOUNT[1]}
        applied = await client.post(
            f"/api/automations/{slug}/apply", json={**run, "account": account}, headers=admin
        )
        assert applied.json()["status"] == "applied" and password not in applied.text
        assert fake.objects["/_security/user/dana"]["password"] == password  # Elasticsearch got it
        # The script leaves a place for it: nothing to type, nothing written.
        script = await client.post(
            f"/api/automations/{slug}/script", json={**run, "values": {"name": "dana"}}, headers=admin
        )
        assert script.status_code == 200 and '"password": "<password>"' in script.json()["content"]
    history = await client.get(f"/api/automations/runs?automation={slug}")
    assert password not in history.text and history.json()[0]["values"]["password"] == "********"
    async with app.state.sessionmaker() as db:
        stored = json.dumps(
            [
                (r.values, r.steps, r.dry_run, r.results)
                for r in (await db.scalars(select(AutomationRun))).all()
            ]
            + [a.details for a in (await db.scalars(select(PortalAudit))).all()]
        )
    assert password not in stored
