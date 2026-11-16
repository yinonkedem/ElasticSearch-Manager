"""The sample document viewer: off unless enabled, admins only, live reads with a separate account, sensitive
values hidden, every view audited, and the documents never stored."""

import base64
import json

import httpx
import respx
from fastapi import FastAPI
from sqlalchemy import select

from esm import samples
from esm.db.models import Cluster, PortalAudit
from tests.conftest import Login, MakeUser
from tests.integration.test_catalog_deep import baseline, family, newest_legacy_index

HITS = {
    "hits": {
        "hits": [
            {
                "_index": "INDEX",
                "_id": "1",
                "_source": {
                    "message": "job done",
                    "user": {"name": "dana", "password": "hunter2"},
                    "api_token": "t",
                },
            },
            {"_index": "INDEX", "_id": "2", "_source": {"message": "job failed", "status": "FAILED"}},
        ]
    }
}


def basic(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def test_sensitive_values_are_hidden() -> None:
    names = samples.sensitive_names("phone")
    doc = {
        "a": 1,
        "Password": "x",
        "card_number": "4111",
        "contact": {"phone": "050", "city": "Haifa"},
        "l": [{"token": 1}],
    }
    hidden, count = samples.redact(doc, names)
    assert hidden == {
        "a": 1,
        "Password": samples.HIDDEN,
        "card_number": samples.HIDDEN,
        "contact": {"phone": samples.HIDDEN, "city": "Haifa"},
        "l": [{"token": samples.HIDDEN}],
    }
    assert count == 4


def test_search_is_small_and_bounded() -> None:
    newest = samples.search_body(50, "newest", None, "@timestamp")
    assert newest["size"] == samples.MAX_DOCUMENTS and newest["sort"] == [
        {"@timestamp": {"order": "desc", "unmapped_type": "date"}}
    ]
    random = samples.search_body(5, "random", "status:FAILED", None)
    assert random["terminate_after"] == samples.RANDOM_SCAN_PER_SHARD
    assert random["query"]["function_score"]["query"] == {
        "query_string": {"query": "status:FAILED", "lenient": True}
    }


async def test_viewer_is_off_unless_enabled_and_only_for_admins(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, headers = await baseline(app, client, make_user, login)
    legacy = await family(client, cluster_id, "app-legacy-*")
    url = f"/api/catalog/families/{legacy['id']}/samples"
    off = await client.post(url, json={}, headers=headers)
    assert off.status_code == 404 and "config.sampleViewer" in off.text

    app.state.settings = app.state.settings.model_copy(update={"sample_viewer": True})
    detail = (await client.get(f"/api/catalog/families/{legacy['id']}")).json()
    assert detail["samples"] == {"enabled": True, "saved_account": None}
    no_account = await client.post(url, json={}, headers=headers)
    assert no_account.status_code == 409 and "account" in no_account.text

    await make_user("viewer1", roles=("viewer",))
    viewer_headers = {"X-CSRF-Token": await login("viewer1")}
    assert (await client.post(url, json={}, headers=viewer_headers)).status_code == 403


async def test_samples_are_read_live_hidden_audited_and_never_stored(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    app.state.settings = app.state.settings.model_copy(update={"sample_viewer": True})
    cluster_id, headers = await baseline(app, client, make_user, login)
    legacy = await family(client, cluster_id, "app-legacy-*")
    url = f"/api/catalog/families/{legacy['id']}/samples"
    index = newest_legacy_index()
    answer = json.loads(json.dumps(HITS).replace("INDEX", index))

    with respx.mock(assert_all_called=True) as es:
        route = es.post(url__regex=rf"https://es-prod-a-0[12]:9200/{index}/_search").mock(
            return_value=httpx.Response(200, json=answer)
        )
        account = {"auth_type": "basic", "username": "esm-sample", "password": "sample-pass"}
        shown = await client.post(
            url, json={"account": account, "remember": True, "size": 2}, headers=headers
        )
        assert shown.status_code == 200, shown.text
        sent = route.calls.last.request
        assert sent.headers["Authorization"] == basic(
            "esm-sample", "sample-pass"
        )  # not the monitoring account
        search = json.loads(sent.content)
        assert search["size"] == 2 and search["sort"][0]["@timestamp"]["order"] == "desc"

        # Saved (encrypted): the next view needs no account.
        again = await client.post(url, json={"order": "random"}, headers=headers)
        assert again.status_code == 200
        assert route.calls.last.request.headers["Authorization"] == basic("esm-sample", "sample-pass")

    body = shown.json()
    assert (body["index"], body["account"], body["saved_account"]) == (index, "esm-sample", "esm-sample")
    first = body["documents"][0]["source"]
    assert (
        first["user"] == {"name": "dana", "password": samples.HIDDEN} and first["api_token"] == samples.HIDDEN
    )
    assert body["hidden_values"] == 2 and body["sorted_by"] == "@timestamp"

    async with app.state.sessionmaker() as db:
        views = list(await db.scalars(select(PortalAudit).where(PortalAudit.action == "catalog.sample_view")))
        assert [v.details["account_kind"] for v in views] == ["entered", "saved"]
        assert all(
            "hunter2" not in json.dumps(v.details) and "job done" not in json.dumps(v.details) for v in views
        )
        cluster = await db.get(Cluster, cluster_id)
        assert cluster is not None and cluster.sample_credentials_enc
        assert "sample-pass" not in cluster.sample_credentials_enc  # encrypted

    # An admin deletes the saved account.
    forgotten = await client.delete(f"/api/admin/clusters/{cluster_id}/sample-account", headers=headers)
    assert forgotten.status_code == 204
    assert (await client.get("/api/admin/clusters")).json()[0]["has_sample_account"] is False


async def test_accounts_that_may_not_read_get_a_clear_answer(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    app.state.settings = app.state.settings.model_copy(update={"sample_viewer": True})
    cluster_id, headers = await baseline(app, client, make_user, login)
    legacy = await family(client, cluster_id, "app-legacy-*")
    url = f"/api/catalog/families/{legacy['id']}/samples"
    account = {"auth_type": "basic", "username": "esm-monitor", "password": "x", "remember": True}
    denied = {
        "error": {"type": "security_exception", "reason": "action [indices:data/read/search] is unauthorized"}
    }
    with respx.mock() as es:
        es.post(url__regex=r"https://es-prod-a-0[12]:9200/.*/_search").mock(
            side_effect=[
                httpx.Response(403, json=denied),
                httpx.Response(401, json={"error": "unauthorized"}),
            ]
        )
        refused = await client.post(url, json={"account": account, "remember": True}, headers=headers)
        rejected = await client.post(url, json={"account": account}, headers=headers)
    assert refused.status_code == 409 and "read privilege" in refused.text
    assert rejected.status_code == 400 and "rejected" in rejected.text
    async with app.state.sessionmaker() as db:
        cluster = await db.get(Cluster, cluster_id)
        assert (
            cluster is not None and cluster.sample_credentials_enc is None
        )  # a failing account is never saved
