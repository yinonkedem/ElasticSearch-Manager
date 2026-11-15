"""Cluster registration, and the catalog built from real captured Elasticsearch answers (no live cluster)."""

import copy
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from esm.ingest.ingestor import Ingestor
from tests.conftest import Login, MakeUser
from tests.fixtures import es_fixture

CA_PATH = Path(__file__).parents[3] / "deploy" / "compose" / ".dev" / "certs" / "ca" / "ca.crt"
CA_PEM = CA_PATH.read_text() if CA_PATH.exists() else None


def items(cluster: str) -> list[dict[str, Any]]:
    """The items the collection jobs would produce, built from the captured answers."""

    def f(call: str) -> Any:
        return copy.deepcopy(es_fixture(cluster, call))

    return [
        {
            "type": "identity",
            "job": "identity",
            "info": f("info"),
            "license": f("license"),
            "nodes": f("nodes_info"),
            "capabilities": f("capabilities"),
        },
        {"type": "health", "job": "health", "health": f("health"), "pending_tasks": 0},
        {"type": "nodes", "job": "nodes", "stats": f("nodes_stats"), "allocation": f("cat_allocation")},
        {
            "type": "objects",
            "job": "objects",
            "snapshots": f("snapshots"),
            "kinds": {
                "index_template": f("index_templates"),
                "component_template": f("component_templates"),
                "legacy_template": f("legacy_templates"),
                "ilm_policy": f("ilm_policies"),
                "cluster_settings": {"cluster": f("cluster_settings")},
                "slm_policy": f("slm_policies"),
                "snapshot_repository": f("snapshot_repositories"),
            },
        },
        {
            "type": "objects",
            "job": "security",
            "snapshots": {},
            "kinds": {
                "user": f("users"),
                "role": f("roles"),
                "role_mapping": f("role_mappings"),
                "api_key": {k["id"]: k for k in f("api_keys")},
            },
        },
        {
            "type": "metadata",
            "job": "metadata",
            "versions": f("index_versions"),
            "mappings": f("mappings"),
            "settings": f("settings"),
            "aliases": f("cat_aliases"),
            "data_streams": f("data_streams"),
            "data_stream_stats": f("data_stream_stats"),
            "ilm": f("ilm_explain"),
            "dsl": f("dsl_explain"),
        },
        {
            "type": "indices",
            "job": "indices",
            "cat": f("cat_indices"),
            "stats": f("index_stats"),
            "top_level_counts": {},
            "collected_at": time.time(),
        },
    ]


async def admin_session(client: httpx.AsyncClient, make_user: MakeUser, login: Login) -> dict[str, str]:
    await make_user("admin1")
    return {"X-CSRF-Token": await login("admin1")}


async def register(client: httpx.AsyncClient, headers: dict[str, str], slug: str = "prod-a") -> int:
    envs = {e["slug"]: e["id"] for e in (await client.get("/api/environments")).json()}
    body = {
        "environment_id": envs["prod"],
        "name": "Prod A",
        "slug": slug,
        "hosts": ["https://es-prod-a-01:9200/", "https://es-prod-a-02:9200"],
        "auth_type": "basic",
        "username": "esm-monitor",
        "password": "secret-pass",
    }
    response = await client.post("/api/admin/clusters", json=body, headers=headers)
    assert response.status_code == 201, response.text
    cluster_id: int = response.json()["id"]
    return cluster_id


async def test_register_and_edit_a_cluster(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    headers = await admin_session(client, make_user, login)
    cluster_id = await register(client, headers)
    listed = (await client.get("/api/admin/clusters")).json()[0]
    assert listed["hosts"] == ["https://es-prod-a-01:9200", "https://es-prod-a-02:9200"]  # normalized
    assert listed["username"] == "esm-monitor" and listed["has_secret"] is True
    assert "password" not in listed and "credentials_enc" not in listed

    # Changing only the user name keeps the stored password.
    response = await client.patch(
        f"/api/admin/clusters/{cluster_id}", json={"username": "esm-reader"}, headers=headers
    )
    assert response.json()["username"] == "esm-reader" and response.json()["has_secret"] is True

    duplicate = await client.post(
        "/api/admin/clusters",
        headers=headers,
        json={
            "environment_id": listed["environment_id"],
            "name": "Again",
            "slug": "prod-a",
            "hosts": ["https://x:9200"],
        },
    )
    assert duplicate.status_code == 409

    assert (await client.delete(f"/api/admin/clusters/{cluster_id}", headers=headers)).status_code == 204
    assert (await client.get("/api/admin/clusters")).json() == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"hosts": ["es-prod-a-01:9200"]}, "is not a node URL"),
        ({"hosts": []}, "at least 1"),
        ({"ca_pem": "not a certificate"}, "PEM"),
        ({"slug": "Prod A"}, "pattern"),
    ],
)
async def test_cluster_validation(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login, change: dict[str, Any], message: str
) -> None:
    headers = await admin_session(client, make_user, login)
    envs = {e["slug"]: e["id"] for e in (await client.get("/api/environments")).json()}
    body = {"environment_id": envs["prod"], "name": "X", "slug": "x", "hosts": ["https://x:9200"], **change}
    response = await client.post("/api/admin/clusters", json=body, headers=headers)
    assert response.status_code == 422
    assert message in response.text


@pytest.mark.skipif(CA_PEM is None, reason="dev CA not created")
async def test_valid_ca_is_accepted(client: httpx.AsyncClient, make_user: MakeUser, login: Login) -> None:
    headers = await admin_session(client, make_user, login)
    envs = {e["slug"]: e["id"] for e in (await client.get("/api/environments")).json()}
    response = await client.post(
        "/api/admin/clusters",
        headers=headers,
        json={
            "environment_id": envs["dev"],
            "name": "Dev",
            "slug": "dev",
            "hosts": ["https://es-dev:9200"],
            "ca_pem": CA_PEM,
        },
    )
    assert response.status_code == 201 and response.json()["has_ca"] is True


async def test_environments_can_be_added(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    headers = await admin_session(client, make_user, login)
    created = await client.post(
        "/api/admin/environments",
        headers=headers,
        json={"slug": "staging", "name": "Staging", "sort_order": 15},
    )
    assert created.status_code == 201
    slugs = [e["slug"] for e in (await client.get("/api/environments")).json()]
    assert slugs == ["prod", "staging", "test", "dev"]


async def test_catalog_from_real_cluster_answers(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    headers = await admin_session(client, make_user, login)
    cluster_id = await register(client, headers)
    ingestor = Ingestor(app.state.sessionmaker)
    for item in items("prod-a"):
        assert await ingestor.apply(cluster_id, item) == 0  # first collection = baseline, no events

    fleet = (await client.get("/api/fleet")).json()
    card = next(env for env in fleet if env["slug"] == "prod")["clusters"][0]
    assert (card["version"], card["health"], card["status"]) == ("9.5.6", "green", "ok")
    assert card["nodes"] == 1 and card["indices"] >= 10 and card["store_bytes"] > 0

    families = {
        f["name"]: f for f in (await client.get(f"/api/catalog/families?cluster_id={cluster_id}")).json()
    }
    assert (
        families["logs-payments.api-prod"]["kind"],
        families["logs-payments.api-prod"]["index_mode"],
        families["logs-payments.api-prod"]["content"],
    ) == ("data_stream", "logsdb", "logs")
    assert families["logs-payments.api-prod"]["lifecycle_policy"] == "payments-logs-30d"
    assert families["metrics-iot.sensors-prod"]["index_mode"] == "time_series"
    assert (families["catalog-products"]["kind"], families["catalog-products"]["content"]) == (
        "alias",
        "search",
    )
    legacy = families["app-legacy-*"]
    assert (legacy["kind"], legacy["conflicts"]) == ("template", 1)
    assert not any(name.startswith(".") for name in families)  # system families are hidden

    detail = (await client.get(f"/api/catalog/families/{legacy['id']}")).json()
    assert set(detail["type_conflicts"]["status"]) == {"long", "text"}
    assert detail["template_summary"]["patterns"] == ["app-legacy-*"]
    assert {"@timestamp": "date", "status": "text"}.items() <= {
        f["path"]: f["type"] for f in detail["fields"]
    }.items()

    hits = (await client.get("/api/catalog/fields?name=status&exact=true")).json()
    assert {h["type"] for h in hits if h["family"] == "app-legacy-*"} == {"long", "text"}

    nodes = (await client.get(f"/api/clusters/{cluster_id}/nodes")).json()
    assert nodes[0]["name"] == "es-prod-a" and nodes[0]["stats"]["heap_pct"] is not None
    templates = (await client.get(f"/api/clusters/{cluster_id}/objects?kind=index_template")).json()
    assert "payments-logs" in {t["name"] for t in templates}
    assert all(not t["builtin"] for t in templates)  # Elastic's built-in templates are hidden by default
    keys = (await client.get(f"/api/clusters/{cluster_id}/objects?kind=api_key")).json()
    assert any(k["summary"]["expiration"] is None for k in keys)  # the planted key without expiry


async def test_changes_become_events(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    headers = await admin_session(client, make_user, login)
    cluster_id = await register(client, headers)
    ingestor = Ingestor(app.state.sessionmaker)
    baseline = items("prod-a")
    for item in baseline:
        await ingestor.apply(cluster_id, item)

    _, health, _, _, _, metadata, indices = items("prod-a")
    health["health"]["status"] = "yellow"
    await ingestor.apply(cluster_id, health)

    # A developer adds a field to the catalog index (Elasticsearch bumps its mapping version).
    name = "catalog-products-v1"
    metadata["versions"][name]["mapping_version"] += 1
    metadata["mappings"][name]["mappings"]["properties"]["discount"] = {"type": "float"}
    await ingestor.apply(cluster_id, metadata)

    # ...and someone deletes one of the legacy daily indices.
    victim = next(row for row in indices["cat"] if row["index"].startswith("app-legacy-"))
    indices["cat"] = [row for row in indices["cat"] if row is not victim]
    await ingestor.apply(cluster_id, indices)

    page = (await client.get(f"/api/activity?cluster_id={cluster_id}")).json()
    by_kind = {e["kind"]: e for e in page["events"]}
    assert by_kind["cluster.health_changed"]["severity"] == "warning"
    assert "discount" in by_kind["index.mapping_changed"]["summary"]
    assert by_kind["index.deleted"]["object_name"] == victim["index"]
    assert [e["id"] for e in page["events"]] == sorted((e["id"] for e in page["events"]), reverse=True)
    warnings = (await client.get(f"/api/activity?cluster_id={cluster_id}&severity=warning")).json()["events"]
    assert {e["kind"] for e in warnings} == {"cluster.health_changed", "index.deleted"}


async def test_viewers_can_read_but_not_administer(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    await make_user("viewer1", roles=("viewer",))
    await make_user("dev1", roles=("developer",))
    await login("viewer1")
    assert (await client.get("/api/fleet")).status_code == 200
    assert (await client.get("/api/catalog/families")).status_code == 200
    assert (await client.get("/api/admin/clusters")).status_code == 403
    await login("dev1")
    assert (await client.get("/api/fleet")).status_code == 403  # developers get their own views in M4
