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
    worker = Scheduler(app.state.sessionmaker, settings, Ingestor(app.state.sessionmaker))

    class Runner:
        slug = "prod-a"

        def scan(self, scan_id: int, on_done: Any) -> None:
            started.append(scan_id)
            self.on_done = on_done

    runner = Runner()
    worker._runners[cluster_id] = ("fingerprint", runner)  # type: ignore[assignment]
    await worker._scans()
    assert started == [first.json()["id"]]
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


async def test_a_scan_wakes_every_job_of_the_cluster_once(monkeypatch: Any) -> None:
    ran: list[str] = []

    async def run_job(job: Any, es: Any, ctx: Any) -> dict[str, Any]:
        ran.append(job.name)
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
    runner = ClusterRunner(1, "c", ClusterConnection(hosts=("https://c:9200",)), FakeIngestor(), None)  # type: ignore[arg-type]
    finished: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()

    async def on_done(scan_id: int, results: dict[str, Any]) -> None:
        finished.set_result(results)

    runner.start()
    try:
        runner.scan(7, on_done)  # before any job's first run (identity starts at once, usage after 2 min)
        results = await asyncio.wait_for(finished, timeout=10)
    finally:
        await runner.stop()
    assert set(results) == set(collect.SCAN_JOBS) and all(r["ok"] for r in results.values())
    assert "usage" not in ran and sorted(set(ran)) == sorted(collect.SCAN_JOBS)
