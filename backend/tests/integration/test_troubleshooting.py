"""The Troubleshooting page end to end: the health check notices a node missing (with no request of its own),
a Nodes scan names it with its server, and a disk block found by the scans is removed with its automation."""

import copy

import httpx
import respx
from fastapi import FastAPI
from sqlalchemy import select

from esm.db.models import EsIndex
from esm.ingest.ingestor import Ingestor
from tests.conftest import Login, MakeUser
from tests.integration.test_catalog_deep import baseline
from tests.integration.test_inventory import items
from tests.integration.test_requests import ADMIN_ACCOUNT, HOSTS, FakeCluster


def topic(page: dict, key: str) -> list[dict]:
    return next(t for t in page["topics"] if t["key"] == key)["found"]


async def test_a_node_missing_then_named_then_back(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, _ = await baseline(app, client, make_user, login)
    ingestor = Ingestor(app.state.sessionmaker)
    page = (await client.get("/api/troubleshooting")).json()
    assert topic(page, "node-down") == []
    assert {t["key"] for t in page["topics"]} >= {"node-down", "disk-full", "cluster-red-yellow", "high-cpu"}

    # A Nodes scan sees a second node.
    identity, health = items("prod-a")[:2]
    first_id, first = next(iter(identity["nodes"].items()))
    second = {
        **copy.deepcopy(first),
        "name": "es-prod-a-2",
        "host": "es-prod-a-2.example.local",
        "ip": "10.0.0.2",
    }
    two = {**identity, "nodes": {first_id: first, "second-node": second}}
    await ingestor.apply(cluster_id, two)
    health["health"]["number_of_nodes"] = 2
    await ingestor.apply(cluster_id, health)

    # Its service stops: the next health check counts one node.
    short = copy.deepcopy(health)
    short["health"]["number_of_nodes"] = 1
    await ingestor.apply(cluster_id, short)
    await ingestor.apply(cluster_id, short)  # said once, not at every check
    events = (await client.get(f"/api/activity?cluster_id={cluster_id}")).json()["events"]
    missing = [e for e in events if e["kind"] == "cluster.nodes_missing"]
    assert len(missing) == 1 and missing[0]["summary"].startswith("1 of 2 nodes are not in the cluster")
    found = topic((await client.get("/api/troubleshooting")).json(), "node-down")
    assert [(f["title"], f["server"]) for f in found] == [
        ("Prod A: 1 of 2 nodes are not in the cluster", None)
    ]

    # A Nodes scan names it, with the server to check.
    await ingestor.apply(cluster_id, identity)
    found = topic((await client.get("/api/troubleshooting")).json(), "node-down")
    named = [f for f in found if f["server"]]
    assert named[0]["server"] == {
        "node": "es-prod-a-2",
        "host": "es-prod-a-2.example.local",
        "ip": "10.0.0.2",
    }
    assert named[0]["severity"] == "critical"  # a production environment

    # Back: the count is whole again, and that is said too.
    await ingestor.apply(cluster_id, two)
    await ingestor.apply(cluster_id, health)
    events = (await client.get(f"/api/activity?cluster_id={cluster_id}")).json()["events"]
    assert "cluster.nodes_back" in {e["kind"] for e in events}

    # Developers and viewers do not see this page: its fixes change clusters.
    await make_user("viewer1", roles=("viewer",))
    await login("viewer1")
    assert (await client.get("/api/troubleshooting")).status_code == 403


async def test_a_disk_block_found_by_the_scans_is_removed_with_its_automation(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, admin = await baseline(app, client, make_user, login)
    async with app.state.sessionmaker() as db:
        index = (
            await db.scalars(
                select(EsIndex)
                .where(EsIndex.cluster_id == cluster_id, ~EsIndex.name.startswith("."))
                .order_by(EsIndex.name)
                .limit(1)
            )
        ).one()
        name = index.name
        index.hidden, index.system = False, False
        index.settings = {"index": {"blocks": {"read_only_allow_delete": "true"}}}
        await db.commit()
    found = topic((await client.get("/api/troubleshooting")).json(), "disk-full")
    blocked = next(f for f in found if f["rule"] == "resilience.read_only")
    assert blocked["apply"]["automation"] == "remove-disk-block"
    assert blocked["apply"]["values"] == {"indices": name}
    assert blocked["apply"]["name"] == "Remove the disk write block from indices"

    run = {"cluster_id": cluster_id, "values": blocked["apply"]["values"]}
    fake = FakeCluster()
    with respx.mock(assert_all_called=False) as mock:
        mock.route(url__regex=HOSTS).mock(side_effect=fake)
        checked = (
            await client.post("/api/automations/remove-disk-block/check", json=run, headers=admin)
        ).json()
        assert [(s["method"], s["path"], s["body"]) for s in checked["steps"]] == [
            ("PUT", f"{name}/_settings", {"index.blocks.read_only_allow_delete": None})
        ]
        account = {"username": ADMIN_ACCOUNT[0], "password": ADMIN_ACCOUNT[1]}
        applied = await client.post(
            "/api/automations/remove-disk-block/apply", json={**run, "account": account}, headers=admin
        )
    assert applied.json()["status"] == "applied", applied.text
    assert fake.writes == [f"PUT /{name}/_settings"]
