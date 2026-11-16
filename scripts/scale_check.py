"""How long does ingest take for a big cluster? (manual check, not part of the test suite)

Builds a synthetic cluster: dated index families plus data streams, N indices in total, then applies the
metadata and sizes items twice: the first run is the baseline (every mapping is new), the second is the steady
state that repeats every few minutes. Uses a throw-away database on the dev PostgreSQL.

    uv run --project backend python scripts/scale_check.py --indices 5000
"""

import argparse
import asyncio
import secrets
import time
from typing import Any

import asyncpg
from esm.db.migrate import upgrade_to_head
from esm.db.models import Cluster, Collector, Environment, EsFamily, EsIndex
from esm.db.session import create_engine, create_sessionmaker
from esm.ingest.ingestor import Ingestor
from sqlalchemy import func, select
from sqlalchemy.engine import make_url

ADMIN_DSN = "postgresql+asyncpg://esm:esm@localhost:5432/postgres"
FIELDS = 60  # fields per mapping


def mapping(family: int) -> dict[str, Any]:
    properties: dict[str, Any] = {"@timestamp": {"type": "date"}, "message": {"type": "match_only_text"}}
    for i in range(FIELDS - 2):
        properties[f"attr_{family % 7}_{i}"] = {"type": "keyword" if i % 3 else "long"}
    return {"properties": properties}


def synthetic_items(total: int, collected_at: float) -> tuple[dict[str, Any], dict[str, Any]]:
    versions: dict[str, Any] = {}
    mappings: dict[str, Any] = {}
    settings: dict[str, Any] = {}
    cat: list[dict[str, Any]] = []
    stats: dict[str, Any] = {}
    streams: list[dict[str, Any]] = []
    stream_count = max(1, total // 50)  # 1 in 5 indices belongs to a data stream (10 backing each)
    n = 0
    for s in range(stream_count):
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
                "indices": [{"index_name": b, "index_uuid": f"u{n + i}"} for i, b in enumerate(backing)],
            }
        )
        for b in backing:
            versions[b] = {
                "settings": {"index": {"uuid": f"u{n}"}},
                "mapping_version": 1,
                "settings_version": 1,
                "aliases_version": 1,
                "state": "open",
                "system": False,
            }
            mappings[b] = {"mappings": mapping(s)}
            settings[b] = {"settings": {"index.mode": "logsdb", "index.hidden": "true"}}
            n += 1
    family = 0
    while n < total:
        for day in range(20):
            if n >= total:
                break
            index = f"legacy{family}-2026.10.{day + 1:02d}"
            versions[index] = {
                "settings": {"index": {"uuid": f"u{n}"}},
                "mapping_version": 1,
                "settings_version": 1,
                "aliases_version": 1,
                "state": "open",
                "system": False,
            }
            mappings[index] = {"mappings": mapping(1000 + family)}
            settings[index] = {"settings": {"index.number_of_replicas": "1"}}
            n += 1
        family += 1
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
            "primaries": {"indexing": {"index_total": 10 * i}},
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
        "collected_at": collected_at,
    }
    indices = {
        "type": "indices",
        "job": "indices",
        "cat": cat,
        "stats": {"indices": stats},
        "top_level_counts": {},
        "collected_at": collected_at,
    }
    return metadata, indices


async def main(total: int) -> None:
    admin = make_url(ADMIN_DSN)
    name = f"esm_scale_{secrets.token_hex(3)}"
    connect = {
        "host": admin.host,
        "port": admin.port,
        "user": admin.username,
        "password": admin.password,
        "database": "postgres",
    }
    conn = await asyncpg.connect(**connect)
    await conn.execute(f'CREATE DATABASE "{name}"')
    await conn.close()
    url = admin.set(database=name).render_as_string(hide_password=False)
    await asyncio.to_thread(upgrade_to_head, url)
    engine = create_engine(url)
    try:
        sessionmaker = create_sessionmaker(engine)
        async with sessionmaker() as db:
            env = await db.scalar(select(Environment).where(Environment.slug == "prod"))
            central = await db.scalar(select(Collector).where(Collector.kind == "central"))
            assert env and central
            cluster = Cluster(
                environment_id=env.id,
                collector_id=central.id,
                slug="big",
                name="Big",
                hosts=["https://big:9200"],
            )
            db.add(cluster)
            await db.commit()
            cluster_id = cluster.id
        ingestor = Ingestor(sessionmaker)
        print(f"Synthetic cluster: {total:,} indices, {FIELDS} fields per mapping")
        for run, label in (
            (1, "first collection (every mapping new)"),
            (2, "steady state (nothing changed)"),
        ):
            metadata, indices = synthetic_items(total, time.time())
            if run == 2:
                metadata["mappings"], metadata["settings"] = {}, {}  # unchanged versions: nothing is re-read
            started = time.perf_counter()
            await ingestor.apply(cluster_id, metadata)
            meta_seconds = time.perf_counter() - started
            started = time.perf_counter()
            await ingestor.apply(cluster_id, indices)
            sizes_seconds = time.perf_counter() - started
            print(f"  {label:40} metadata {meta_seconds:6.2f} s   sizes {sizes_seconds:6.2f} s")
        async with sessionmaker() as db:
            rows = await db.scalar(select(func.count()).select_from(EsIndex))
            families = await db.scalar(select(func.count()).select_from(EsFamily))
        print(f"  stored: {rows:,} indices in {families:,} families")
    finally:
        await engine.dispose()
        conn = await asyncpg.connect(**connect)
        await conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        await conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--indices", type=int, default=5000)
    asyncio.run(main(parser.parse_args().indices))
