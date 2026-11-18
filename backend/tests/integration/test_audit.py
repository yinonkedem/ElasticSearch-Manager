"""Who did what, end to end: an admin connects prod-a's audit stream, the worker reads it into the telemetry
store, the seeded delete in the change timeline gets its author, and the audit pages show it."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import respx
from fastapi import FastAPI
from sqlalchemy import select

from esm.audit.tail import AuditReader
from esm.clusters import secret_box
from esm.config import Settings
from esm.db.models import AuditPrincipal, AuditSource, ChangeEvent, Project
from esm.telemetry.config import SETTING, save_setting
from tests.conftest import Login, MakeUser
from tests.integration.test_catalog_deep import baseline

FIXTURE = Path(__file__).parent.parent / "fixtures" / "audit" / "raw-prod-a.json"
SOURCE = r"https://es-prod-a-0\d:9200/.*"
TELEMETRY = r"https://telemetry:9200/.*"
DELETE_AT = datetime(2026, 11, 15, 8, 22, 46, tzinfo=UTC)  # dev-bob's seeded delete (second seed run)


def _ms(value: str) -> int:
    return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)


def _shifted(hits: list[dict[str, Any]], delta: timedelta) -> list[dict[str, Any]]:
    """The captured events moved in time, so they are recent whenever the test runs."""
    for hit in hits:
        source = hit["_source"]
        at = datetime.fromisoformat(source["@timestamp"].replace("Z", "+00:00")) + delta
        source["@timestamp"] = at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        if "timestamp" in source:  # the audit log's own format: 2026-11-15T08:22:46,295+0000
            own = datetime.fromisoformat(source["timestamp"].replace(",", ".")) + delta
            source["timestamp"] = own.strftime("%Y-%m-%dT%H:%M:%S,") + f"{own.microsecond // 1000:03d}+0000"
    return hits


class FakeAuditStream:
    """The audit data stream on prod-a: what the reader and the "Test" button ask of it."""

    def __init__(self, delta: timedelta) -> None:
        captured = _shifted(json.loads(FIXTURE.read_text()), delta)
        self.hits = sorted(captured, key=lambda h: h["_source"]["@timestamp"])
        self.pits = 0

    def _window(self, query: dict[str, Any]) -> list[dict[str, Any]]:
        bounds = query["bool"]["filter"][0]["range"]["@timestamp"]
        return [h for h in self.hits if bounds["gte"] <= _ms(h["_source"]["@timestamp"]) < bounds["lt"]]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content) if request.content else {}
        if path == "/_security/user/_has_privileges":
            return httpx.Response(200, json={"has_all_requested": True})
        if path.endswith("/_pit"):
            self.pits += 1
            return httpx.Response(200, json={"id": f"pit-{self.pits}"})
        if path == "/_pit" and request.method == "DELETE":
            return httpx.Response(200, json={"succeeded": True})
        if path.endswith("/_count"):
            return httpx.Response(200, json={"count": len(self._window(body["query"]))})
        if path == "/_search":  # a page of a window, read from a point in time
            window = self._window(body["query"])
            start = body.get("search_after", [None, -1])[1] + 1
            page = [
                {**h, "sort": [_ms(h["_source"]["@timestamp"]), start + n]}
                for n, h in enumerate(window[start:])
            ]
            return httpx.Response(200, json={"hits": {"hits": page[: body["size"]]}})
        if path.endswith("/_search"):
            return self._search(body)
        return httpx.Response(404, json={"error": {"type": "not_found", "reason": path}})

    def _search(self, body: dict[str, Any]) -> httpx.Response:
        terms = (body.get("query") or {}).get("bool", {}).get("filter", [{}])[0].get("terms")
        if terms:  # the other events of some requests
            wanted = set(terms["request.id"])
            found = [h for h in self.hits if (h["_source"].get("request") or {}).get("id") in wanted]
            return httpx.Response(200, json={"hits": {"hits": found}})
        if "aggs" in body:  # the Test button's summary of the last day
            uuids: dict[str, int] = {}
            for hit in self.hits:
                uuid = hit["_source"]["cluster"]["uuid"]
                uuids[uuid] = uuids.get(uuid, 0) + 1
            notable = [h for h in reversed(self.hits) if h["_source"]["event"]["action"] != "access_granted"][
                :5
            ]
            return httpx.Response(
                200,
                json={
                    "hits": {"total": {"value": len(self.hits)}, "hits": []},
                    "aggregations": {
                        "uuids": {"buckets": [{"key": k, "doc_count": v} for k, v in uuids.items()]},
                        "notable": {"newest": {"hits": {"hits": notable}}},
                    },
                },
            )
        return httpx.Response(200, json={"hits": {"hits": self.hits[-1:]}})  # the newest document


class FakeTelemetry:
    """The telemetry store: keeps what is written, answers the matching searches."""

    def __init__(self) -> None:
        self.docs: dict[str, dict[str, dict[str, Any]]] = {}
        self.refused = 0  # documents written again (same id): Elasticsearch answers 409

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "PUT":
            return httpx.Response(200, json={"acknowledged": True})
        lines = [json.loads(line) for line in request.content.decode().splitlines() if line.strip()]
        if path == "/_bulk":
            items = []
            for action, doc in zip(lines[::2], lines[1::2], strict=True):
                target = action["create"]
                stored = self.docs.setdefault(target["_index"], {})
                if target["_id"] in stored:
                    self.refused += 1
                    items.append({"create": {"status": 409}})
                else:
                    stored[target["_id"]] = doc
                    items.append({"create": {"status": 201}})
            return httpx.Response(200, json={"items": items})
        if path == "/_msearch":
            return httpx.Response(
                200,
                json={
                    "responses": [
                        self._find(h["index"], b) for h, b in zip(lines[::2], lines[1::2], strict=True)
                    ]
                },
            )
        if path.endswith("/_search"):
            return httpx.Response(
                200, json=self._find(path.strip("/").split("/")[0], lines[0] if lines else {})
            )
        return httpx.Response(404, json={"error": {"type": "not_found", "reason": path}})

    def _find(self, index: str, body: dict[str, Any]) -> dict[str, Any]:
        found = []
        for doc_id, doc in self.docs.get(index, {}).items():
            if all(
                self._matches(doc, clause)
                for clause in body.get("query", {}).get("bool", {}).get("filter", [])
            ):
                found.append({"_id": doc_id, "_source": doc, "sort": [_ms(doc["@timestamp"]), doc_id]})
        found.sort(key=lambda h: h["sort"], reverse=True)
        return {"hits": {"hits": found[: body.get("size", 10)]}}

    @staticmethod
    def _matches(doc: dict[str, Any], clause: dict[str, Any]) -> bool:
        def value(path: str) -> Any:
            node: Any = doc
            for part in path.split("."):
                node = node.get(part) if isinstance(node, dict) else None
            return node

        kind, spec = next(iter(clause.items()))
        field, wanted = next(iter(spec.items()))
        if kind == "term":
            return value(field) == wanted or (isinstance(value(field), list) and wanted in value(field))
        if kind == "terms":
            return value(field) in wanted
        if kind == "range":
            at = _ms(value(field))
            return _ms(wanted["gte"]) <= at <= _ms(wanted["lte"])
        return True


async def _setup(app: FastAPI, settings: Settings) -> None:
    box = secret_box(settings)
    async with app.state.sessionmaker() as db:
        raw = {
            "enabled": True,
            "hosts": ["https://telemetry:9200"],
            "tls_mode": "strict",
            "credentials_enc": box.encrypt({"username": "esm-telemetry", "password": "x"}),
            "prefix": "esm",
        }
        await save_setting(db, SETTING, raw)
        await db.commit()


async def test_the_seeded_delete_gets_its_author(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login, settings: Settings
) -> None:
    cluster_id, headers = await baseline(app, client, make_user, login)
    await _setup(app, settings)
    # The newest captured event is from 2026-11-17 11:21: move everything so it is two hours ago.
    delta = datetime.now(UTC) - timedelta(hours=2) - datetime(2026, 11, 17, 11, 21, tzinfo=UTC)
    deleted_at = DELETE_AT + delta
    stream, store = FakeAuditStream(delta), FakeTelemetry()
    with respx.mock(assert_all_called=False) as mock:
        mock.route(url__regex=SOURCE).mock(side_effect=stream)
        mock.route(url__regex=TELEMETRY).mock(side_effect=store)

        tested = (
            await client.post(
                "/api/admin/audit/sources/test", json={"cluster_id": cluster_id}, headers=headers
            )
        ).json()
        assert tested["ok"] and tested["profile"] == "raw"
        assert {c["cluster"] for c in tested["clusters"]} == {"Prod A", None}  # prod-b is not registered here
        created = await client.post(
            "/api/admin/audit/sources", json={"cluster_id": cluster_id, "history_days": 6}, headers=headers
        )
        assert created.status_code == 201, created.text

        # The change the collector noticed a minute after dev-bob deleted the index.
        async with app.state.sessionmaker() as db:
            db.add(
                ChangeEvent(
                    ts=deleted_at + timedelta(minutes=1),
                    since=deleted_at - timedelta(minutes=4),
                    cluster_id=cluster_id,
                    kind="index.deleted",
                    object_kind="index",
                    object_name="app-legacy-2026.11.05",
                    summary="Index app-legacy-2026.11.05 deleted",
                    details={},
                )
            )
            await db.commit()

        results = await AuditReader(app.state.sessionmaker, settings).run()
        assert all(r["ok"] for r in results.values()), results

    async with app.state.sessionmaker() as db:
        source = await db.scalar(select(AuditSource))
        assert source and source.status == "ok" and source.pending_upper_ms is None
        assert str(cluster_id) in source.stats["clusters"]
        assert (
            "KwTsiTQ6SKGm7cPwNUnxDg" in source.stats["unknown_clusters"]
        )  # prod-b's events: not this portal's
        deleted = await db.scalar(
            select(ChangeEvent).where(ChangeEvent.object_name == "app-legacy-2026.11.05")
        )
        assert deleted and deleted.actor
        assert (deleted.actor["status"], deleted.actor["user"], deleted.actor["match"]) == (
            "found",
            "dev-bob",
            "name",
        )
        assert deleted.actor["ip"] == "172.19.0.1" and deleted.actor["action"] == "indices:admin/delete"
        alice = await db.scalar(select(AuditPrincipal).where(AuditPrincipal.key == "user:dev-alice"))
        assert alice and alice.last_failed_at and alice.last_denied_at and "payments_writer" in alice.roles

    events = store.docs["esm-audit-events"]
    summaries = {doc["summary"] for doc in events.values()}
    assert "dev-bob deleted index app-legacy-2026.11.05" in summaries
    assert "dev-alice was refused a search or read on catalog-products" in summaries
    assert all(doc["cluster"]["id"] == str(cluster_id) for doc in events.values())
    activity = store.docs["esm-audit-activity"]
    assert sum(doc["requests"] for doc in activity.values()) > 0
    written = len(activity) + len(events)

    # Reading the same history again (after a crash, say) writes the same ids: nothing is counted twice.
    async with app.state.sessionmaker() as db:
        source = await db.scalar(select(AuditSource))
        assert source
        source.cursor_ms = source.started_ms
        await db.commit()
    with respx.mock(assert_all_called=False) as mock:
        mock.route(url__regex=SOURCE).mock(side_effect=stream)
        mock.route(url__regex=TELEMETRY).mock(side_effect=store)
        await AuditReader(app.state.sessionmaker, settings).run()
        assert len(store.docs["esm-audit-activity"]) + len(store.docs["esm-audit-events"]) == written
        assert store.refused == written

        # The audit pages: the events kept one by one, and one principal.
        page = (await client.get("/api/audit/events?kind=admin&range=30d")).json()
        assert page["configured"] and any(e["summary"].startswith("dev-bob deleted") for e in page["events"])
        bob = next(e for e in page["events"] if e["summary"].startswith("dev-bob deleted"))
        assert bob["cluster"] == "Prod A" and bob["principal"]["key"] == "user:dev-bob"

        detail = (await client.get("/api/audit/principals/user:dev-alice?range=30d")).json()
        assert detail["name"] == "dev-alice" and detail["seen"][0]["cluster"] == "Prod A"
        assert any(e["kind"] == "failed" for e in detail["events"])

    # An admin says which project an application's account belongs to.
    async with app.state.sessionmaker() as db:
        project = Project(slug="legacy", name="Legacy app")
        db.add(project)
        await db.commit()
        project_id = project.id
    assigned = await client.put(
        "/api/audit/principals/user:dev-bob/project", json={"project_id": project_id}, headers=headers
    )
    assert assigned.status_code == 200 and assigned.json()["source"] == "assigned"
    status = (await client.get("/api/audit/status")).json()
    assert status["sources"] == 1 and status["clusters"] == [cluster_id]


async def test_viewers_read_audit_pages_and_only_admins_connect_streams(
    client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    await make_user("viewer1", roles=("viewer",))
    await make_user("dev1", roles=("developer",))
    viewer = {"X-CSRF-Token": await login("viewer1")}
    assert (await client.get("/api/audit/summary")).json() == {
        "configured": False,
        "error": None,
        "requests": 0,
        "denied": 0,
        "failed": 0,
        "categories": [],
        "timeline": None,
        "principals": [],
        "targets": [],
        "patterns": [],
    }
    assert (await client.get("/api/admin/audit/sources")).status_code == 403
    assert (
        await client.put("/api/audit/principals/user:x/project", json={"project_id": None}, headers=viewer)
    ).status_code == 403
    await login("dev1")
    assert (await client.get("/api/audit/events")).status_code == 403
