"""A project's life after its first request: anyone in it asks for a change (it starts from the current setup,
and only what differs is set up), then for its retirement (access ends, the data stays: only the DBA team
deletes data). Its report shows what it has, end to end."""

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import respx
from fastapi import FastAPI
from sqlalchemy import select

from esm.db.models import EsObject, PortalAudit, Project
from tests.conftest import Login, MakeUser
from tests.integration.test_catalog_deep import baseline
from tests.integration.test_requests import ADMIN_ACCOUNT, HOSTS, FakeCluster, request_form

ACCOUNT = {"username": ADMIN_ACCOUNT[0], "password": ADMIN_ACCOUNT[1]}
STREAM = "logs-orders.events-prod"


async def _set_up(
    client: httpx.AsyncClient, rid: int, cluster_id: int, admin: dict[str, str]
) -> dict[str, Any]:
    approved = await client.post(
        f"/api/requests/{rid}/approve", json={"target_cluster_id": cluster_id}, headers=admin
    )
    assert approved.status_code == 200, approved.text
    dry = (await client.post(f"/api/requests/{rid}/plan/dry-run", headers=admin)).json()
    assert dry["conflicts"] == 0, dry
    applied = await client.post(f"/api/requests/{rid}/plan/apply", json=ACCOUNT, headers=admin)
    assert applied.status_code == 200, applied.text
    out: dict[str, Any] = applied.json()
    out["dry"] = dry
    return out


async def test_a_project_changes_then_retires_and_its_data_stays(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, _ = await baseline(app, client, make_user, login)
    await make_user("dana", roles=("developer",))
    await make_user("eli", roles=("developer",))
    fake = FakeCluster()
    with respx.mock(assert_all_called=False) as mock:
        mock.route(url__regex=HOSTS).mock(side_effect=fake)

        # The project's first request, set up the usual way.
        dev = {"X-CSRF-Token": await login("dana")}
        first = (
            await client.post("/api/requests", json={"title": "Orders", "form": request_form()}, headers=dev)
        ).json()
        await client.post(f"/api/requests/{first['id']}/transition", json={"action": "submit"}, headers=dev)
        admin = {"X-CSRF-Token": await login("admin1")}
        assert (await _set_up(client, first["id"], cluster_id, admin))["plan"]["status"] == "verified"
        project_id = (await client.get(f"/api/requests/{first['id']}")).json()["project_id"]

        # Someone outside the project cannot ask for it.
        outsider = {"X-CSRF-Token": await login("eli")}
        refused = await client.post(
            f"/api/projects/{project_id}/requests", json={"kind": "change"}, headers=outsider
        )
        assert refused.status_code == 403

        # Dana asks for a change: it starts from what is set up now.
        dev = {"X-CSRF-Token": await login("dana")}
        change = (
            await client.post(f"/api/projects/{project_id}/requests", json={"kind": "change"}, headers=dev)
        ).json()
        assert change["kind"] == "change" and change["base_number"] == first["number"]
        assert change["form"]["datasets"] == first["form"]["datasets"] and change["changes"] == []
        form = change["form"]
        events = form["datasets"][0]
        events["fields"].append(
            {"path": "order.channel", "type": "keyword", "use": "filter", "dimension": False}
        )
        events["retention_days"] = 30
        cid = change["id"]
        # A change cannot remove a dataset that is set up.
        await client.put(
            f"/api/requests/{cid}",
            json={"title": change["title"], "form": {**form, "datasets": [events]}},
            headers=dev,
        )
        removed = await client.post(f"/api/requests/{cid}/transition", json={"action": "submit"}, headers=dev)
        assert removed.status_code == 422 and "customers" in removed.json()["detail"]
        saved = (
            await client.put(
                f"/api/requests/{cid}", json={"title": change["title"], "form": form}, headers=dev
            )
        ).json()
        assert {(c["key"], c["change"]) for c in saved["changes"]} == {
            ("field", "added"),
            ("retention_days", "changed"),
        }
        sent = await client.post(f"/api/requests/{cid}/transition", json={"action": "submit"}, headers=dev)
        assert sent.json()["status"] == "submitted"

        # The DBA sets it up: only what differs changes, no new keys, the new field reaches today's data.
        admin = {"X-CSRF-Token": await login("admin1")}
        before = len(fake.writes)
        done = await _set_up(client, cid, cluster_id, admin)
        plan = done["plan"]
        by_key = {s["key"]: s for s in plan["steps"]}
        assert not any(s["kind"] == "api_key" for s in plan["steps"]) and done["keys"] == []
        assert by_key["lifecycle:orders.events-lifecycle"]["action"] == "update"
        assert (
            by_key[f"mapping:{STREAM}"]["action"] == "update"
            and by_key["role:orders-writer"]["action"] == "unchanged"
        )
        assert by_key["mapping:orders-customers"]["action"] == "unchanged"
        assert plan["status"] == "verified"
        assert f"PUT /{STREAM}/_mapping" in fake.writes[before:]
        assert "channel" in fake.mappings[STREAM]["order"]["properties"]

        # Dana retires the project.
        dev = {"X-CSRF-Token": await login("dana")}
        retire = (
            await client.post(
                f"/api/projects/{project_id}/requests",
                json={
                    "kind": "retire",
                    "retire": {"reason": "Moved to the new platform", "data": "Keep it 90 days"},
                },
                headers=dev,
            )
        ).json()
        assert retire["kind"] == "retire" and retire["missing"] == []
        await client.post(f"/api/requests/{retire['id']}/transition", json={"action": "submit"}, headers=dev)
        admin = {"X-CSRF-Token": await login("admin1")}
        before = len(fake.writes)
        done = await _set_up(client, retire["id"], cluster_id, admin)
        steps = {s["key"]: s for s in done["plan"]["steps"]}
        assert steps["invalidate_keys:orders"]["action"] == "delete"
        assert steps["delete_role_mapping:orders-readers"]["action"] == "delete"
        assert steps["delete_role:orders-writer"]["action"] == "delete"
        assert done["plan"]["status"] == "verified"
        assert all(w.startswith("DELETE /_security/") for w in fake.writes[before:])
        assert all(key["invalidated"] for key in fake.keys)
        # The data and what made it stay.
        assert f"/_data_stream/{STREAM}" in fake.objects and "/_index_template/orders.events" in fake.objects
        finished = (await client.get(f"/api/requests/{retire['id']}")).json()
        assert finished["status"] == "active" and finished["project_retired"]
        again = await client.post(
            f"/api/projects/{project_id}/requests", json={"kind": "change"}, headers=admin
        )
        assert again.status_code == 409

    # The report: for the project's people; the delete script for admins of retired projects only.
    dev = {"X-CSRF-Token": await login("dana")}
    report = (await client.get(f"/api/projects/{project_id}/report")).json()
    assert report["retired_at"] and report["can_delete_script"] is False
    assert [r["kind"] for r in report["requests"]] == ["retire", "change", "new"]
    assert [c["id"] for c in report["clusters"]] == [cluster_id]
    assert (await client.get(f"/api/projects/{project_id}/report/delete-script")).status_code == 403
    await login("admin1")
    script = await client.get(f"/api/projects/{project_id}/report/delete-script")
    assert script.status_code == 200 and "READ EVERY LINE" in script.text
    async with app.state.sessionmaker() as db:
        project = await db.get(Project, project_id)
        assert project is not None and project.retired_by == "admin1"
        actions = set(
            await db.scalars(select(PortalAudit.action).where(PortalAudit.action.like("request.create_%")))
        )
        assert actions == {"request.create_change", "request.create_retire"}
        assert await db.scalar(select(PortalAudit.id).where(PortalAudit.action == "project.delete_script"))


async def test_a_project_on_two_clusters_is_retired_when_its_access_ends_on_both(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, _ = await baseline(app, client, make_user, login)
    await make_user("dana", roles=("developer",))
    fake = FakeCluster()
    with respx.mock(assert_all_called=False) as mock:
        mock.route(url__regex=HOSTS).mock(side_effect=fake)
        dev = {"X-CSRF-Token": await login("dana")}
        first = (
            await client.post("/api/requests", json={"title": "Orders", "form": request_form()}, headers=dev)
        ).json()
        await client.post(f"/api/requests/{first['id']}/transition", json={"action": "submit"}, headers=dev)
        admin = {"X-CSRF-Token": await login("admin1")}
        await _set_up(client, first["id"], cluster_id, admin)
        project_id = (await client.get(f"/api/requests/{first['id']}")).json()["project_id"]

        # The portal saw the project's writer role on both clusters (an earlier request set up Prod B).
        envs = {e["slug"]: e["id"] for e in (await client.get("/api/environments")).json()}
        other = await client.post(
            "/api/admin/clusters",
            json={
                "environment_id": envs["prod"],
                "name": "Prod B",
                "slug": "prod-b",
                "hosts": ["https://es-prod-a-03:9200"],
                "auth_type": "basic",
                "username": "esm-monitor",
                "password": "secret-pass",
            },
            headers=admin,
        )
        assert other.status_code == 201, other.text
        other_id = other.json()["id"]
        async with app.state.sessionmaker() as db:
            for cid in (cluster_id, other_id):
                await db.merge(
                    EsObject(
                        cluster_id=cid,
                        kind="role",
                        name="orders-writer",
                        hash="0" * 64,
                        body={"metadata": {"managed_by": "esm", "project": "orders"}},
                        last_seen_at=datetime.now(UTC) - timedelta(minutes=1),
                    )
                )
            await db.commit()

        async def retire_on(target: int) -> dict[str, Any]:
            dev = {"X-CSRF-Token": await login("dana")}
            retire = (
                await client.post(
                    f"/api/projects/{project_id}/requests",
                    json={"kind": "retire", "retire": {"reason": "Moved to the new platform"}},
                    headers=dev,
                )
            ).json()
            await client.post(
                f"/api/requests/{retire['id']}/transition", json={"action": "submit"}, headers=dev
            )
            admin = {"X-CSRF-Token": await login("admin1")}
            assert (await _set_up(client, retire["id"], target, admin))["plan"]["status"] == "verified"
            out: dict[str, Any] = (await client.get(f"/api/requests/{retire['id']}")).json()
            return out

        # Retired on Prod A: its access there is done (before the portal looks again), not on Prod B.
        on_a = await retire_on(cluster_id)
        assert on_a["status"] == "active" and not on_a["project_retired"]
        assert [c["name"] for c in on_a["access_on"]] == ["Prod B"]
        assert any("other clusters" in (a["body"] or "") for a in on_a["activity"] if a["kind"] == "comment")
        # Retired on Prod B too: no cluster has its access, the project is retired.
        on_b = await retire_on(other_id)
        assert on_b["project_retired"] and on_b["access_on"] == []
