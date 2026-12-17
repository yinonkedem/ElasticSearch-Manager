"""The cluster report from collected data: systems and patterns by the naming rule, data streams under their
own name, a system given to a project by one rule, the naming settings, the downloaded page, and Scan now."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from fastapi import FastAPI
from sqlalchemy import select

from esm.collect import scheduler as collect
from esm.collect.scheduler import ClusterRunner, Scheduler
from esm.config import Settings
from esm.db.models import ClusterScan, PortalAudit
from esm.es.client import ClusterConnection
from esm.ingest.ingestor import Ingestor
from tests.conftest import Login, MakeUser
from tests.integration.test_catalog_deep import baseline


def by_pattern(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {g["pattern"]: g for g in report["groups"]}


async def test_the_report_groups_collected_indices_by_system(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, _ = await baseline(app, client, make_user, login)
    report = (await client.get(f"/api/clusters/{cluster_id}/report")).json()
    groups = by_pattern(report)
    legacy = groups["app-legacy*"]
    assert (legacy["system"], legacy["subsystem"], legacy["granularity"]) == ("app", "legacy", "daily")
    payments = groups["logs-payments.api-prod"]  # a data stream: one pattern, its system from the dataset
    assert (payments["system"], payments["granularity"]) == ("payments", "data stream")
    assert groups["metrics-iot.sensors-prod"]["system"] == "iot"
    assert not any(p.startswith(".") or p == "ilm-history-7" for p in groups)  # hidden and internal: left out
    assert report["meta"]["projects"] and report["meta"]["history_source"] == "portal"
    assert report["meta"]["history_note"]  # no telemetry store in the tests
    cluster = report["cluster"]
    assert cluster["status"] and cluster["disk_nodes"] and cluster["watermark"]["kind"] == "ratio"
    assert cluster["watermark"]["headroom_bytes"] == 200 * 1024**3  # 9.5 with the default watermark
    assert {link["system"] for link in report["links"]} >= {"app", "payments", "iot"}
    assert report["collected_at"]


async def test_a_system_rule_gives_the_whole_system_to_a_project(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, admin = await baseline(app, client, make_user, login)
    project = (
        await client.post("/api/projects", json={"slug": "app", "name": "App team"}, headers=admin)
    ).json()
    report = (await client.get(f"/api/clusters/{cluster_id}/report")).json()
    link = next(x for x in report["links"] if x["system"] == "app")
    assert link["suggest_project_id"] == project["id"] and link["rule_id"] is None

    bad = await client.post(
        f"/api/projects/{project['id']}/rules", json={"kind": "system", "pattern": "app-x"}, headers=admin
    )
    assert bad.status_code == 422
    rule = await client.post(
        f"/api/projects/{project['id']}/rules", json={"kind": "system", "pattern": "app"}, headers=admin
    )
    assert rule.status_code == 201, rule.text
    assert rule.json()["kind"] == "system" and rule.json()["owns"] >= 1
    again = await client.post(
        f"/api/projects/{project['id']}/rules", json={"kind": "system", "pattern": "APP"}, headers=admin
    )
    assert again.status_code == 409

    report = (await client.get(f"/api/clusters/{cluster_id}/report")).json()
    assert by_pattern(report)["app-legacy*"]["owners"] == [
        {"id": project["id"], "name": "App team", "slug": "app"}
    ]
    system = next(s for s in report["systems"] if s["system"] == "app")
    assert system["unowned"] == 0
    link = next(x for x in report["links"] if x["system"] == "app")
    assert link["rule_project_id"] == project["id"] and link["suggest_project_id"] is None
    detail = (await client.get(f"/api/projects/{project['id']}")).json()
    assert [(r["kind"], r["pattern"]) for r in detail["rules"]] == [("system", "app")]


async def test_admins_set_the_naming_rule_and_viewers_read_it(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, admin = await baseline(app, client, make_user, login)
    bad = await client.put("/api/report-naming", json={"separators": "-x"}, headers=admin)
    assert bad.status_code == 422
    saved = await client.put(
        "/api/report-naming", json={"separators": "-_", "patterns": ["app-legacy-2026.11.1*"]}, headers=admin
    )
    assert saved.status_code == 200, saved.text
    groups = by_pattern((await client.get(f"/api/clusters/{cluster_id}/report")).json())
    assert groups["app-legacy-2026.11.1*"]["index_count"] == 5  # the 10th to the 14th
    assert groups["app-legacy*"]["index_count"] == 6

    await make_user("val", roles=("viewer",))
    viewer = {"X-CSRF-Token": await login("val")}
    assert (await client.get("/api/report-naming")).json()["patterns"] == ["app-legacy-2026.11.1*"]
    assert (
        await client.put("/api/report-naming", json={"separators": "-"}, headers=viewer)
    ).status_code == 403


async def test_the_report_downloads_as_one_page_in_the_readers_language(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, _ = await baseline(app, client, make_user, login)
    page = await client.get(f"/api/clusters/{cluster_id}/report.html")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert page.headers["content-disposition"].startswith('attachment; filename="index-report-prod-a-')
    assert '<html lang="en" dir="ltr">' in page.text and "logs-payments.api-prod" in page.text
    hebrew = await client.get(f"/api/clusters/{cluster_id}/report.html", headers={"Accept-Language": "he"})
    assert '<html lang="he" dir="rtl">' in hebrew.text


async def test_scan_now_is_asked_once_and_the_worker_runs_it(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login, settings: Settings
) -> None:
    cluster_id, admin = await baseline(app, client, make_user, login)
    first = await client.post(f"/api/clusters/{cluster_id}/scans", headers=admin)
    assert first.status_code == 201 and first.json()["status"] == "requested"
    again = await client.post(f"/api/clusters/{cluster_id}/scans", headers=admin)
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]

    # The worker starts it on the cluster's runner, and records it when every job has run.
    started: list[int] = []
    asked: list[list[str]] = []
    worker = Scheduler(app.state.sessionmaker, settings, Ingestor(app.state.sessionmaker))

    class Runner:
        slug = "prod-a"

        def scan(self, scan_id: int, jobs: list[str], on_done: Any) -> None:
            started.append(scan_id)
            asked.append(jobs)
            self.on_done = on_done

    runner = Runner()
    worker._runners[cluster_id] = ("fingerprint", runner)  # type: ignore[assignment]
    await worker._scans()
    assert started == [first.json()["id"]]
    # Everything but field usage, identity first: nodes, objects, security, health... components last.
    assert asked == [collect.scan_jobs(collect.EVERYTHING)] and asked[0][0] == "identity"
    assert "usage" not in asked[0] and asked[0][-1] == "components"
    running = (await client.get(f"/api/clusters/{cluster_id}/scans/latest")).json()
    assert running["status"] == "running" and running["started_at"]
    await runner.on_done(
        started[0], {"health": {"ok": True, "ms": 5}, "security": {"ok": False, "error": "403"}}
    )
    done = (await client.get(f"/api/clusters/{cluster_id}/scans/latest")).json()
    assert done["status"] == "done" and done["jobs"]["health"]["ok"] and "security" in done["error"]

    # A scan nobody can run, or one that runs too long, ends as failed.
    async with app.state.sessionmaker() as db:
        nobody = ClusterScan(cluster_id=cluster_id, requested_at=datetime.now(UTC) - timedelta(minutes=1))
        db.add(nobody)
        await db.commit()
        nobody_id = nobody.id
    worker._runners.clear()
    await worker._scans()
    async with app.state.sessionmaker() as db:
        stuck = await db.get(ClusterScan, nobody_id)
        assert stuck is not None and stuck.status == "failed" and "does not collect" in (stuck.error or "")
        long_ago = ClusterScan(
            cluster_id=cluster_id,
            status="running",
            requested_at=datetime.now(UTC) - timedelta(minutes=20),
            started_at=datetime.now(UTC) - timedelta(minutes=11),
        )
        db.add(long_ago)
        await db.commit()
        long_id = long_ago.id
    await worker._scans()
    async with app.state.sessionmaker() as db:
        late = await db.get(ClusterScan, long_id)
        assert late is not None and late.status == "failed" and "10 minutes" in (late.error or "")
    async with app.state.sessionmaker() as db:
        actions = set(
            await db.scalars(select(PortalAudit.action).where(PortalAudit.action == "cluster.scan"))
        )
        assert actions == {"cluster.scan"}


async def test_each_scan_button_reads_its_own_part(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login, settings: Settings
) -> None:
    cluster_id, admin = await baseline(app, client, make_user, login)
    nodes = await client.post(
        f"/api/clusters/{cluster_id}/scans", json={"kinds": ["nodes", "components"]}, headers=admin
    )
    assert nodes.status_code == 201 and nodes.json()["kinds"] == ["components", "nodes"]
    bad = await client.post(
        f"/api/clusters/{cluster_id}/scans", json={"kinds": ["everything"]}, headers=admin
    )
    assert bad.status_code == 422
    assert collect.scan_jobs(["nodes", "components"]) == ["identity", "nodes", "components"]
    assert collect.scan_jobs(["indices", "health"]) == ["health", "metadata", "indices", "shards"]
    assert collect.scan_jobs(["audit"]) == []

    # The audit scan reads the audit logs stored on that cluster: here there are none.
    worker = Scheduler(app.state.sessionmaker, settings, Ingestor(app.state.sessionmaker))
    audit = await worker._read_audit(cluster_id)
    assert not audit["ok"] and "No audit log source" in audit["error"]

    # Recent scans, newest first, with what each one read and who asked.
    recent = (await client.get(f"/api/clusters/{cluster_id}/scans", headers=admin)).json()
    assert [s["kinds"] for s in recent] == [["components", "nodes"]] and recent[0]["requested_by"]


def fake_jobs(monkeypatch: Any, ran: list[str], delay: float = 0) -> Any:
    """Jobs that only note that they ran (and how many ran at once), and an ingestor that keeps nothing."""
    running: list[int] = [0, 0]  # now, most at once

    async def run_job(job: Any, es: Any, ctx: Any) -> dict[str, Any]:
        running[0] += 1
        running[1] = max(running[1], running[0])
        ran.append(job.name)
        await asyncio.sleep(delay)
        running[0] -= 1
        return {"job": job.name, "duration_ms": 1}

    class Context:
        reachable = True

    class FakeIngestor:
        async def job_context(self, cluster_id: int) -> Context:
            return Context()

        async def apply(self, cluster_id: int, item: dict[str, Any]) -> int:
            return 0

        async def apply_error(self, cluster_id: int, job: str, exc: BaseException) -> None:
            raise AssertionError(exc)

    monkeypatch.setattr(collect, "run_job", run_job)
    return FakeIngestor(), running


async def test_a_scan_runs_its_jobs_one_after_another(monkeypatch: Any) -> None:
    ran: list[str] = []
    ingestor, _ = fake_jobs(monkeypatch, ran, delay=0.05)
    connection = ClusterConnection(hosts=("https://c:9200",))
    runner = ClusterRunner(1, "c", connection, ingestor, None)
    finished: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()

    async def on_done(scan_id: int, results: dict[str, Any]) -> None:
        finished.set_result(results)

    runner.start()
    try:
        everything = collect.scan_jobs(collect.EVERYTHING)
        runner.scan(7, everything, on_done)  # before most jobs' first run (usage after 2 min)
        results = await asyncio.wait_for(finished, timeout=20)
    finally:
        await runner.stop()
    assert list(results) == everything and all(r["ok"] for r in results.values())
    assert "usage" not in ran and set(ran) == set(everything)


async def test_on_demand_reads_only_health_by_itself(monkeypatch: Any) -> None:
    ran: list[str] = []
    ingestor, running = fake_jobs(monkeypatch, ran, delay=0.05)
    connection = ClusterConnection(hosts=("https://c:9200",))
    runner = ClusterRunner(1, "c", connection, ingestor, None, automatic=False)
    finished: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()

    async def on_done(scan_id: int, results: dict[str, Any]) -> None:
        finished.set_result(results)

    runner.start()
    try:
        await asyncio.sleep(4)  # every job that runs at start (identity at once ... components after 15 s)
        assert sorted(ran) == ["health", "identity"]  # what the cluster is, and its health: nothing else
        running[1] = 0
        runner.scan(8, collect.scan_jobs(["indices"]), on_done)
        results = await asyncio.wait_for(finished, timeout=10)
        await asyncio.sleep(0.5)
    finally:
        await runner.stop()
    assert list(results) == ["metadata", "indices", "shards"]
    assert sorted(ran) == ["health", "identity", "indices", "metadata", "shards"]  # each once
    assert running[1] == 1  # one job at a time


async def test_the_components_scan_shows_servers_and_llms(
    app: FastAPI, client: httpx.AsyncClient, make_user: MakeUser, login: Login
) -> None:
    cluster_id, admin = await baseline(app, client, make_user, login)
    empty = (await client.get(f"/api/clusters/{cluster_id}/components", headers=admin)).json()
    assert empty["scanned_at"] is None and [s["node"]["name"] for s in empty["servers"]] == ["es-prod-a"]

    item = {
        "type": "components",
        "job": "components",
        "since": "now-1h",
        "connections": {
            "n": {
                "name": "es-prod-a",
                "http": {
                    "clients": [
                        {
                            "agent": "Logstash/8.19.2 (OS=Linux)",
                            "remote_address": "10.0.0.30:1",
                            "request_count": 9,
                        },
                        {"agent": "beats", "remote_address": "172.19.0.2:2", "request_count": 3},
                    ]
                },
            }
        },
        "names": {"data_streams": ["filebeat-8.19.2"], "indices": [".monitoring-logstash-7-2026.12.17"]},
        "inference": [
            {
                "inference_id": "nomic",
                "task_type": "text_embedding",
                "service": "openai",
                "service_settings": {},
            }
        ],
        "models": [],
        # The account may not count the Beats data: noted, and the rest still shows.
        "errors": {
            "activity": {"status": 403, "reason": "security_exception: action [indices:data/read/search]"}
        },
    }
    await Ingestor(app.state.sessionmaker).apply(cluster_id, item)
    found = (await client.get(f"/api/clusters/{cluster_id}/components", headers=admin)).json()
    assert found["scanned_at"] and not found["activity_ok"] and found["errors"]["activity"]["status"] == 403
    node, logstash = found["servers"]
    assert node["os"] == "Red Hat Enterprise Linux 9.8 (Plow)"  # what Elasticsearch says of its server
    assert [c["kind"] for c in node["components"]] == ["beats"]
    assert logstash["ip"] == "10.0.0.30" and logstash["components"][0]["version"] == "8.19.2"
    assert found["names"]["beats"] == {"filebeat": ["8.19.2"]} and found["names"]["monitoring"] == [
        "logstash"
    ]
    assert [m["id"] for m in found["inference"]] == ["nomic"]
    detail = (await client.get(f"/api/clusters/{cluster_id}", headers=admin)).json()
    assert detail["collection"] == "on_demand" and detail["jobs"]["components"]["ok"]
