"""Does the portal stay responsive with big clusters? (make scale-check; not part of the test suite)

Builds synthetic clusters in a throw-away database on the dev PostgreSQL: N indices each (daily index families
and data streams), with the identity, nodes, templates, roles, users and API keys of the captured prod-a cluster,
scaled up. Then times what the worker and people do, each against a budget:

1. collection: the first full read (every mapping new) and the steady state (nothing changed), per cluster
2. a day of changes: indices created, deleted and remapped, which become change events
3. ownership of every index pattern, and the advisor's checks
4. the API pages people open (through the app itself, signed in as an admin)

    uv run --project backend python scripts/scale_check.py --indices 10000 --clusters 2

The script fails (exit code 1) when a step is over its budget.
"""

import argparse
import asyncio
import copy
import json
import secrets
import statistics
import sys
import time
from pathlib import Path
from typing import Any

import asyncpg
import httpx
from esm.advisor.engine import run_advisor
from esm.auth.passwords import hash_password
from esm.config import Settings
from esm.crypto import generate_key
from esm.db.migrate import upgrade_to_head
from esm.db.models import Cluster, Collector, Environment, EsFamily, EsIndex, OwnershipRule, Project, User
from esm.db.session import create_engine, create_sessionmaker
from esm.ingest.ingestor import Ingestor
from esm.main import create_app
from esm.ownership import assign_owners
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

ADMIN_DSN = "postgresql+asyncpg://esm:esm@localhost:5432/postgres"
FIXTURES = next((Path(__file__).resolve().parent.parent / "backend/tests/fixtures/es").glob("prod-a-*"))
FIELDS = 60  # fields per mapping
PROJECTS = 30
EXTRA_USERS, EXTRA_ROLES, EXTRA_KEYS, EXTRA_TEMPLATES = 300, 200, 150, 150
CHANGED = 100  # indices created, deleted and remapped in "a day of changes"
# Budgets in seconds. API pages: the median of 3 calls, and the slowest call.
BUDGET = {"first collection": 60.0, "steady state": 30.0, "a day of changes": 30.0, "ownership": 30.0, "advisor": 60.0}
PAGE_MEDIAN, PAGE_MAX = 1.0, 2.5
ADMIN_PASSWORD = "scale-check-pass"  # noqa: S105 - a throw-away database


def fixture(call: str) -> Any:
    return copy.deepcopy(json.loads((FIXTURES / f"{call}.json").read_text()))


def mapping(family: int, extra: int = 0) -> dict[str, Any]:
    properties: dict[str, Any] = {"@timestamp": {"type": "date"}, "message": {"type": "match_only_text"}}
    for i in range(FIELDS - 2 + extra):
        properties[f"attr_{family % 7}_{i}"] = {"type": "keyword" if i % 3 else "long"}
    return {"properties": properties}


def _version(uuid: str, mapping_version: int = 1) -> dict[str, Any]:
    return {
        "settings": {"index": {"uuid": uuid}},
        "mapping_version": mapping_version,
        "settings_version": 1,
        "aliases_version": 1,
        "state": "open",
        "system": False,
    }


def synthetic_indices(total: int, prefix: str, day: int = 0) -> tuple[dict[str, Any], dict[str, Any]]:
    """metadata and indices items for `total` indices; `day` > 0 changes CHANGED of them each way."""
    versions: dict[str, Any] = {}
    mappings: dict[str, Any] = {}
    settings: dict[str, Any] = {}
    streams: list[dict[str, Any]] = []
    n = 0
    for s in range(max(1, total // 50)):  # 1 in 5 indices belongs to a data stream (10 backing indices each)
        name = f"logs-app{s}.service-prod"
        backing = [f".ds-{name}-2026.11.{d + 1:02d}-{d + 1:06d}" for d in range(10)]
        streams.append(
            {
                "name": name,
                "generation": 10,
                "template": "logs",
                "ilm_policy": "logs",
                "hidden": False,
                "system": False,
                "status": "GREEN",
                "indices": [{"index_name": b, "index_uuid": f"{prefix}u{n + i}"} for i, b in enumerate(backing)],
            }
        )
        for b in backing:
            versions[b] = _version(f"{prefix}u{n}")
            mappings[b] = {"mappings": mapping(s)}
            settings[b] = {"settings": {"index.mode": "logsdb", "index.hidden": "true"}}
            n += 1
    family = 0
    while n < total:
        for d in range(20):
            if n >= total:
                break
            index = f"legacy{family}-2026.10.{d + 1:02d}"
            remapped = day and family < CHANGED // 20 and d == 19
            versions[index] = _version(f"{prefix}u{n}", 2 if remapped else 1)
            mappings[index] = {"mappings": mapping(1000 + family, extra=3 if remapped else 0)}
            settings[index] = {"settings": {"index.number_of_replicas": "1"}}
            n += 1
        family += 1
    if day:
        legacy = [name for name in versions if name.startswith("legacy")]
        for gone in legacy[-CHANGED:]:  # deleted
            del versions[gone], mappings[gone], settings[gone]
        for i in range(CHANGED):  # created
            index = f"fresh{i % 5}-2026.11.{i // 5 + 1:02d}"
            versions[index] = _version(f"{prefix}new{i}")
            mappings[index] = {"mappings": mapping(5000 + i % 5)}
            settings[index] = {"settings": {"index.number_of_replicas": "0"}}
    cat: list[dict[str, Any]] = []
    stats: dict[str, Any] = {}
    for i, (index, meta) in enumerate(versions.items()):
        uuid = meta["settings"]["index"]["uuid"]
        cat.append(
            {
                "index": index,
                "uuid": uuid,
                "health": "green",
                "status": "open",
                "pri": "1",
                "rep": "1",
                "docs.count": str(1000 + i),
                "docs.deleted": "0",
                "store.size": str(5_000_000 + i),
                "pri.store.size": str(2_500_000 + i),
                "creation.date": "1794000000000",
            }
        )
        stats[index] = {
            "uuid": uuid,
            "primaries": {"indexing": {"index_total": 10 * i * (day + 1)}},
            "total": {"search": {"query_total": i, "query_time_in_millis": 3 * i}},
        }
    metadata = {
        "type": "metadata",
        "job": "metadata",
        "versions": versions,
        "mappings": mappings,
        "settings": settings,
        "aliases": [],
        "data_streams": streams,
        "data_stream_stats": [],
        "ilm": {},
        "dsl": {},
    }
    indices = {"type": "indices", "job": "indices", "cat": cat, "stats": {"indices": stats}, "top_level_counts": {}}
    return metadata, indices


def cluster_items(uuid: str) -> list[dict[str, Any]]:
    """identity, health, nodes and objects: prod-a's, with a unique uuid and many more of each object."""
    info = fixture("info")
    info["cluster_uuid"] = uuid
    users = fixture("users") | {f"app-user-{i}": {"username": f"app-user-{i}", "roles": ["reader"]} for i in range(EXTRA_USERS)}
    roles = fixture("roles") | {
        f"team{i}-reader": {"indices": [{"names": [f"legacy{i}-*"], "privileges": ["read"]}]} for i in range(EXTRA_ROLES)
    }
    keys = {k["id"]: k for k in fixture("api_keys")} | {
        f"key{i}": {"id": f"key{i}", "name": f"app-{i}", "username": "elastic", "expiration": None if i % 10 == 0 else 1802254614949}
        for i in range(EXTRA_KEYS)
    }
    templates = fixture("index_templates")
    for i in range(EXTRA_TEMPLATES):
        templates[f"legacy{i}"] = {"index_patterns": [f"legacy{i}-*"], "template": {"settings": {"number_of_shards": 1}}}
    return [
        {"type": "identity", "job": "identity", "info": info, "license": fixture("license"), "nodes": fixture("nodes_info"), "capabilities": fixture("capabilities")},
        {"type": "health", "job": "health", "health": fixture("health"), "pending_tasks": 0},
        {"type": "nodes", "job": "nodes", "stats": fixture("nodes_stats"), "allocation": fixture("cat_allocation")},
        {
            "type": "objects",
            "job": "objects",
            "snapshots": fixture("snapshots"),
            "kinds": {
                "index_template": templates,
                "component_template": fixture("component_templates"),
                "legacy_template": fixture("legacy_templates"),
                "ilm_policy": fixture("ilm_policies"),
                "cluster_settings": {"cluster": fixture("cluster_settings")},
                "slm_policy": fixture("slm_policies"),
                "snapshot_repository": fixture("snapshot_repositories"),
            },
        },
        {
            "type": "objects",
            "job": "security",
            "snapshots": {},
            "kinds": {"user": users, "role": roles, "role_mapping": fixture("role_mappings"), "api_key": keys},
        },
    ]


class Report:
    def __init__(self) -> None:
        self.failed: list[str] = []

    def step(self, label: str, seconds: float, budget: float, note: str = "") -> None:
        ok = seconds <= budget
        if not ok:
            self.failed.append(label)
        print(f"  {'ok  ' if ok else 'SLOW'} {label:44} {seconds:7.2f} s  (budget {budget:g} s) {note}")


async def timed(coro: Any) -> tuple[float, Any]:
    started = time.perf_counter()
    result = await coro
    return time.perf_counter() - started, result


async def pages(url: str, clusters: list[int], report: Report) -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=url,
        secure_cookies=False,
        log_json=False,
        log_level="WARNING",
        master_keys=generate_key(),
    )
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with app.state.sessionmaker() as db:
            db.add(User(username="scale-admin", password_hash=hash_password(ADMIN_PASSWORD), roles=["admin"]))
            await db.commit()
            family = await db.scalar(select(EsFamily).where(EsFamily.kind == "data_stream").limit(1))
            project = await db.scalar(select(Project).limit(1))
            assert family and project
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://scale", timeout=120) as client:
            signed_in = await client.post("/api/auth/login", json={"username": "scale-admin", "password": ADMIN_PASSWORD})
            signed_in.raise_for_status()
            first = clusters[0]
            for label, path in [
                ("fleet", "/api/fleet"),
                ("cluster page", f"/api/clusters/{first}"),
                ("cluster indices (all)", f"/api/clusters/{first}/indices"),
                ("cluster data streams", f"/api/clusters/{first}/data-streams"),
                ("cluster index templates", f"/api/clusters/{first}/objects?kind=index_template"),
                ("cluster API keys", f"/api/clusters/{first}/objects?kind=api_key"),
                ("catalog (every pattern)", "/api/catalog/families"),
                ("index pattern page", f"/api/catalog/families/{family.id}"),
                ("index pattern history", f"/api/catalog/families/{family.id}/history"),
                ("field search", "/api/catalog/fields?name=attr_3_7"),
                ("activity (newest 100)", "/api/activity"),
                ("projects", "/api/projects"),
                ("project page", f"/api/projects/{project.id}"),
                ("unowned patterns", "/api/ownership/unowned"),
                ("advisor findings", "/api/advisor/findings"),
                ("advisor rules", "/api/advisor/rules"),
                ("report: usage by project", "/api/reports/showback"),
                ("report: capacity", "/api/reports/capacity"),
                ("requests", "/api/requests"),
            ]:
                times = []
                size = 0
                for _ in range(3):
                    started = time.perf_counter()
                    response = await client.get(path)
                    times.append(time.perf_counter() - started)
                    response.raise_for_status()
                    size = len(response.content)
                median, worst = statistics.median(times), max(times)
                ok = median <= PAGE_MEDIAN and worst <= PAGE_MAX
                if not ok:
                    report.failed.append(label)
                print(
                    f"  {'ok  ' if ok else 'SLOW'} {label:44} {median:7.2f} s  (slowest {worst:.2f} s, "
                    f"{size / 1024:,.0f} KB)"
                )


async def main(total: int, cluster_count: int) -> int:
    admin = make_url(ADMIN_DSN)
    name = f"esm_scale_{secrets.token_hex(3)}"
    connect = {"host": admin.host, "port": admin.port, "user": admin.username, "password": admin.password}
    conn = await asyncpg.connect(**connect, database="postgres")
    await conn.execute(f'CREATE DATABASE "{name}"')
    await conn.close()
    url = admin.set(database=name).render_as_string(hide_password=False)
    await asyncio.to_thread(upgrade_to_head, url)
    engine = create_engine(url)
    report = Report()
    try:
        sessionmaker = create_sessionmaker(engine)
        async with sessionmaker() as db:
            env = await db.scalar(select(Environment).where(Environment.slug == "prod"))
            central = await db.scalar(select(Collector).where(Collector.kind == "central"))
            assert env and central
            clusters = [
                Cluster(environment_id=env.id, collector_id=central.id, slug=f"big-{c}", name=f"Big {c}", hosts=[f"https://big-{c}:9200"])
                for c in range(cluster_count)
            ]
            db.add_all(clusters)
            for p in range(PROJECTS):
                project = Project(slug=f"team{p}", name=f"Team {p}")
                db.add(project)
                await db.flush()
                db.add(OwnershipRule(project_id=project.id, pattern=f"legacy{p}-*", created_by="scale"))
            await db.commit()
            ids = [c.id for c in clusters]
        ingestor = Ingestor(sessionmaker)
        print(f"{cluster_count} synthetic cluster(s) of {total:,} indices, {FIELDS} fields per mapping")
        for cluster_id in ids:
            for item in cluster_items(f"uuid-{cluster_id}"):
                await ingestor.apply(cluster_id, item)
        for label, day in (("first collection", 0), ("steady state", 0), ("a day of changes", 1)):
            seconds = 0.0
            for cluster_id in ids:
                metadata, indices = synthetic_indices(total, f"c{cluster_id}", day)
                if label == "steady state":
                    metadata["mappings"], metadata["settings"] = {}, {}  # unchanged versions: nothing is re-read
                for item in (metadata, indices):
                    item["collected_at"] = time.time()
                    took, _ = await timed(ingestor.apply(cluster_id, item))
                    seconds += took
            report.step(f"{label} ({cluster_count} x metadata + sizes)", seconds, BUDGET[label])
        async with sessionmaker() as db:
            took, assigned = await timed(assign_owners(db))
            await db.commit()
        report.step("ownership of every index pattern", took, BUDGET["ownership"], f"({assigned:,} changed)")
        took, result = await timed(run_advisor(sessionmaker))
        report.step("advisor (every rule, every cluster)", took, BUDGET["advisor"], f"({result.seen:,} findings)")
        async with sessionmaker() as db:
            rows = await db.scalar(select(func.count()).select_from(EsIndex).where(EsIndex.deleted_at.is_(None)))
            families = await db.scalar(select(func.count()).select_from(EsFamily))
        print(f"  stored: {rows:,} indices in {families:,} index patterns")
        print("API pages (median of 3 calls; budget", f"{PAGE_MEDIAN:g} s, slowest {PAGE_MAX:g} s):")
        await pages(url, ids, report)
    finally:
        await engine.dispose()
        conn = await asyncpg.connect(**connect, database="postgres")
        await conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        await conn.close()
    if report.failed:
        print(f"\nOver budget: {', '.join(report.failed)}")
        return 1
    print("\nEverything within budget.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--indices", type=int, default=10_000, help="indices per cluster")
    parser.add_argument("--clusters", type=int, default=2)
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.indices, args.clusters)))
