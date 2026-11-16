"""The catalog deep dive on real captured answers: field origins and template drift, mapping history,
field usage and on-demand disk usage."""

import asyncio
import copy
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import respx
from fastapi import FastAPI
from sqlalchemy import select

from esm.config import Settings
from esm.db.models import Cluster, FamilyMappingVersion, MappingBlob, PortalAudit
from esm.housekeeping import run_housekeeping
from esm.ingest.ingestor import Ingestor
from tests.conftest import Login, MakeUser
from tests.fixtures import es_fixture
from tests.integration.test_inventory import admin_session, items, register


async def baseline(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> tuple[int, dict[str, str]]:
    headers = await admin_session(client, make_user, login)
    cluster_id = await register(client, headers)
    ingestor = Ingestor(app.state.sessionmaker)
    for item in items("prod-a"):
        await ingestor.apply(cluster_id, item)
    return cluster_id, headers


async def family(client: httpx.AsyncClient, cluster_id: int, name: str) -> dict[str, Any]:
    found = {
        f["name"]: f for f in (await client.get(f"/api/catalog/families?cluster_id={cluster_id}")).json()
    }
    return found[name]


def newest_legacy_index() -> str:
    return max(n for n in es_fixture("prod-a", "mappings") if n.startswith("app-legacy-"))


async def test_fields_show_where_they_came_from(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, _ = await baseline(app, client, make_user, login)
    legacy = await family(client, cluster_id, "app-legacy-*")
    # The template defines @timestamp and message; documents added host.name and status by themselves.
    assert legacy["drift"]["template"] == "app-legacy"
    assert legacy["drift"]["dynamic"] >= 3 and legacy["drift"]["template"] == "app-legacy"

    detail = (await client.get(f"/api/catalog/families/{legacy['id']}")).json()
    origin = {f["path"]: f["origin"] for f in detail["fields"]}
    assert origin["@timestamp"] == "template" and origin["message"] == "template"
    assert origin["host.name"] == "dynamic" and origin["status"] == "dynamic"
    assert detail["fields_limit"] == 1000 and detail["versions"] == 2

    template = (await client.get(f"/api/catalog/families/{legacy['id']}/template")).json()
    assert template["template"]["name"] == "app-legacy" and template["index"] == newest_legacy_index()
    assert {"host.name", "status"} <= {f["path"] for f in template["dynamic_fields"]}
    assert template["from_template"] == ["@timestamp", "message"]

    # A template with dynamic: false (payments) gets no field by dynamic mapping.
    payments = await family(client, cluster_id, "logs-payments.api-prod")
    assert payments["drift"]["dynamic"] == 0
    detail = (await client.get(f"/api/catalog/families/{payments['id']}/template")).json()
    assert [c["name"] for c in detail["components"]] == ["payments-logs@mappings", "payments-logs@settings"]
    assert detail["dynamic"] == "false"

    # A pattern without a template: no origins, and an empty template answer.
    orders = await family(client, cluster_id, "catalog-products")
    assert orders["drift"] is None
    assert (await client.get(f"/api/catalog/families/{orders['id']}/template")).json()["template"] is None


async def test_mapping_history_keeps_every_version(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, _ = await baseline(app, client, make_user, login)
    legacy = await family(client, cluster_id, "app-legacy-*")
    history = (await client.get(f"/api/catalog/families/{legacy['id']}/history")).json()
    first, second = history["versions"]
    # The first collection sees both at once: the indices' creation order numbers them.
    assert first["first_index_created_at"] < second["first_index_created_at"]
    assert first["change"] is None
    assert {"path": "status", "from": "long", "to": "text"} in second["change"]["retyped"]
    assert {"path": "status.keyword", "type": "keyword"} in second["change"]["added"]

    # Later, a developer adds a field to the newest index: a third version, and an event with the diff.
    metadata = copy.deepcopy(items("prod-a")[5])
    name = newest_legacy_index()
    metadata["versions"][name]["mapping_version"] += 1
    metadata["mappings"][name]["mappings"]["properties"]["trace"] = {
        "properties": {"id": {"type": "keyword"}}
    }
    await Ingestor(app.state.sessionmaker).apply(cluster_id, metadata)

    history = (await client.get(f"/api/catalog/families/{legacy['id']}/history")).json()
    third = history["versions"][-1]
    assert (third["number"], third["first_index"], third["indices"]) == (3, name, 1)
    assert {f["path"] for f in third["change"]["added"]} == {"trace", "trace.id"}
    assert history["versions"][1]["indices"] == second["indices"] - 1  # that index moved to version 3
    changed = next(e for e in history["events"] if e["kind"] == "index.mapping_changed")
    assert changed["object_name"] == name and changed["details"]["added"]

    diff = (await client.get(f"/api/catalog/mapping-diff?old={first['hash']}&new={third['hash']}")).json()
    assert "trace.id" in diff["summary"]
    body = (await client.get(f"/api/catalog/mappings/{third['hash']}")).json()
    assert body["body"]["properties"]["trace"]["properties"]["id"] == {"type": "keyword"}


async def test_template_updates_show_which_fields_changed(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, _ = await baseline(app, client, make_user, login)
    ingestor = Ingestor(app.state.sessionmaker)
    # Saving a template again only moves its modified date (Elasticsearch 9): not a change.
    objects = copy.deepcopy(items("prod-a")[3])
    template = objects["kinds"]["index_template"]["app-legacy"]
    template["modified_date_millis"] = template.get("modified_date_millis", 0) + 60_000
    assert await ingestor.apply(cluster_id, objects) == 0

    template["template"]["mappings"]["properties"]["status"] = {"type": "keyword"}
    assert await ingestor.apply(cluster_id, objects) == 1

    legacy = await family(client, cluster_id, "app-legacy-*")
    events = (await client.get(f"/api/catalog/families/{legacy['id']}/history")).json()["events"]
    updated = next(e for e in events if e["kind"] == "index_template.updated")
    assert (
        updated["summary"] == "Index template app-legacy updated (template): mapping 1 field(s) added: status"
    )
    assert updated["details"]["mapping"]["added"] == [{"path": "status", "type": "keyword"}]


async def test_field_usage_per_family(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, _ = await baseline(app, client, make_user, login)
    started = int(datetime(2026, 11, 10, tzinfo=UTC).timestamp() * 1000)
    shard = {
        "tracking_started_at_millis": started,
        "stats": {
            "fields": {
                "message": {"any": 3, "inverted_index": {"terms": 3}, "doc_values": 0, "points": 0},
                "status.keyword": {"any": 2, "inverted_index": {"terms": 0}, "doc_values": 2},
                "_id": {"any": 9},  # Elasticsearch's own fields are not reported
            }
        },
    }
    usage = {"type": "usage", "job": "usage", "indices": {newest_legacy_index(): {"shards": [shard]}}}
    await Ingestor(app.state.sessionmaker).apply(cluster_id, usage)

    legacy = await family(client, cluster_id, "app-legacy-*")
    assert legacy["field_usage_since"].startswith("2026-11-10")
    fields = {
        f["path"]: f for f in (await client.get(f"/api/catalog/families/{legacy['id']}")).json()["fields"]
    }
    assert fields["message"]["usage"] == {"any": 3, "search": 3, "doc_values": 0, "stored": 0, "knn": 0}
    assert fields["status.keyword"]["usage"]["doc_values"] == 2
    assert fields["host.name"]["usage"]["any"] == 0  # tracked, never searched

    # Patterns that were not sampled have no usage yet (null, not zero).
    payments = await family(client, cluster_id, "logs-payments.api-prod")
    detail = (await client.get(f"/api/catalog/families/{payments['id']}")).json()
    assert all(f["usage"] is None for f in detail["fields"])


DISK_USAGE_ANSWER = {
    "_shards": {"total": 1, "successful": 1, "failed": 0},
    "INDEX": {
        "store_size": "12kb",
        "store_size_in_bytes": 12288,
        "all_fields": {"total": "10kb", "total_in_bytes": 10240, "inverted_index": {"total_in_bytes": 4096}},
        "fields": {
            "_source": {"total_in_bytes": 6144, "stored_fields_in_bytes": 6144, "inverted_index": {}},
            "message": {
                "total_in_bytes": 4096,
                "inverted_index": {"total_in_bytes": 4000},
                "norms_in_bytes": 96,
            },
        },
    },
}


async def test_disk_usage_runs_in_the_background(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, headers = await baseline(app, client, make_user, login)
    legacy = await family(client, cluster_id, "app-legacy-*")
    url = f"/api/catalog/families/{legacy['id']}/disk-usage"

    async def allow(ok: bool) -> None:
        async with app.state.sessionmaker() as db:
            cluster = await db.get(Cluster, cluster_id)
            assert cluster is not None
            cluster.capabilities = {**cluster.capabilities, "disk_usage": {"ok": ok, "optional": True}}
            await db.commit()

    # Without the optional privilege, the portal says how to enable it.
    await allow(False)
    refused = await client.post(url, json={}, headers=headers)
    assert refused.status_code == 409 and "esm_disk_usage" in refused.text
    await allow(True)

    index = newest_legacy_index()
    answer = copy.deepcopy(DISK_USAGE_ANSWER)
    answer[index] = answer.pop("INDEX")
    with respx.mock(assert_all_called=True) as es:
        route = es.post(url__regex=rf"https://es-prod-a-0[12]:9200/{index}/_disk_usage").mock(
            return_value=httpx.Response(200, json=answer)
        )
        started = await client.post(url, json={}, headers=headers)
        assert started.status_code == 202, started.text
        assert (started.json()["status"], started.json()["index_name"]) == ("running", index)
        await asyncio.gather(*app.state.background)
        assert route.calls.last.request.url.params["flush"] == "false"  # read-only analysis

    report = (await client.get(url)).json()[0]
    assert report["status"] == "done", report
    assert report["result"]["store_bytes"] == 12288
    assert report["result"]["fields"]["message"]["inverted_index"] == 4000
    async with app.state.sessionmaker() as db:
        audit = await db.scalar(select(PortalAudit).where(PortalAudit.action == "catalog.disk_usage"))
        assert audit is not None and audit.target_id == f"prod-a/{index}"


async def test_housekeeping_keeps_mappings_that_history_shows(
    app: FastAPI, settings: Settings, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, _ = await baseline(app, client, make_user, login)
    long_ago = datetime.now(UTC) - timedelta(days=500)
    async with app.state.sessionmaker() as db:
        db.add(MappingBlob(hash="h" * 64, body={}, field_count=0, last_stored_at=long_ago))
        db.add(
            FamilyMappingVersion(
                cluster_id=cluster_id,
                family_key="gone",
                hash="h" * 64,
                first_seen_at=long_ago,
                last_seen_at=datetime.now(UTC) - timedelta(days=10),
                first_index="gone-000001",
            )
        )
        await db.commit()
    removed = await run_housekeeping(app.state.sessionmaker, settings)
    assert removed["unused_mappings"] == 0  # still shown in the history of "gone"

    async with app.state.sessionmaker() as db:
        version = await db.get(FamilyMappingVersion, (cluster_id, "gone", "h" * 64))
        assert version is not None
        version.last_seen_at = long_ago  # past the history retention
        await db.commit()
    removed = await run_housekeeping(app.state.sessionmaker, settings)
    assert (removed["old_mapping_versions"], removed["unused_mappings"]) == (1, 1)
