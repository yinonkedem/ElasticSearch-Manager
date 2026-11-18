"""Load realistic demo data into the four dev clusters (make seed). Safe to run again.

Besides normal data it plants known problems the portal must find later: a field type conflict across
daily indices, an oversharded index, an index near its field limit, an ILM error, a superuser account,
an API key without expiry, a yellow cluster, and audit-worthy actions (denied search, failed logins,
an index deleted by a developer).
"""

import json
import math
import os
import random
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
CA = ROOT / "deploy" / "compose" / ".dev" / "certs" / "ca" / "ca.crt"
PASSWORD = os.environ.get("ES_PASSWORD", "esm-dev-pass")
USER_PASSWORD = "dev-user-pass-123"  # noqa: S105 - dev-only demo accounts
# The account the sample document viewer may save (deploy/es-setup/esm_sample_reader-role.json).
SAMPLE_USER, SAMPLE_PASSWORD = "esm-sample", "esm-sample-pass"
SAMPLE_ROLE = json.loads((ROOT / "deploy" / "es-setup" / "esm_sample_reader-role.json").read_text())
# The read-only account ES Manager uses (same role as deploy/es-setup/esm_monitor-role.json).
MONITOR_USER, MONITOR_PASSWORD = "esm-monitor", "esm-monitor-pass"
MONITOR_ROLE = json.loads((ROOT / "deploy" / "es-setup" / "esm_monitor-role.json").read_text())
# Lets the same account read the audit log stream (deploy/es-setup/esm_audit_reader-role.json).
AUDIT_ROLE = json.loads((ROOT / "deploy" / "es-setup" / "esm_audit_reader-role.json").read_text())
# Each portal keeps its history (charts) on a cluster of its own environment: es-dev for the main dev portal,
# es-prod-a for the prod portal (make run-prod).
TELEMETRY_USER, TELEMETRY_PASSWORD = "esm-telemetry", "esm-telemetry-pass"
TELEMETRY_ROLE = json.loads((ROOT / "deploy" / "es-setup" / "esm_telemetry_writer-role.json").read_text())
CLUSTERS = {
    "prod-a": "https://localhost:9201",
    "prod-b": "https://localhost:9202",
    "test": "https://localhost:9203",
    "dev": "https://localhost:9204",
}
NOW = datetime.now(UTC)
rng = random.Random(42)  # noqa: S311 - deterministic demo data, not security


class ES:
    def __init__(self, name: str, url: str, auth: tuple[str, str] = ("elastic", PASSWORD)) -> None:
        self.name = name
        self.url = url
        self.http = httpx.Client(base_url=url, auth=auth, verify=str(CA), timeout=60)

    def as_user(self, username: str, password: str = USER_PASSWORD) -> "ES":
        return ES(self.name, self.url, (username, password))

    def call(self, method: str, path: str, body: Any = None, ok: tuple[int, ...] = (200, 201)) -> Any:
        response = self.http.request(method, path, json=body)
        if response.status_code not in ok:
            raise RuntimeError(
                f"{self.name}: {method} {path} -> {response.status_code} {response.text[:400]}"
            )
        return response.json() if response.content else None

    def put(self, path: str, body: Any) -> Any:
        return self.call("PUT", path, body)

    def exists(self, path: str) -> bool:
        return self.http.head(path).status_code == 200

    def bulk(self, index: str, docs: list[dict[str, Any]], *, ids: list[str] | None = None) -> None:
        lines = []
        for i, doc in enumerate(docs):
            action = {"index": {"_index": index, "_id": ids[i]}} if ids else {"create": {"_index": index}}
            lines += [json.dumps(action), json.dumps(doc)]
        response = self.http.post(
            "/_bulk?refresh=wait_for",
            content="\n".join(lines) + "\n",
            headers={"Content-Type": "application/x-ndjson"},
        )
        result = response.json()
        if response.status_code >= 300 or result.get("errors"):
            first = next((i for i in result.get("items", []) if next(iter(i.values())).get("error")), result)
            raise RuntimeError(f"{self.name}: bulk into {index} failed: {json.dumps(first)[:400]}")


def ago(**delta: float) -> str:
    return (NOW - timedelta(**delta)).isoformat()


# ---------------------------------------------------------------- shared setup
def base_setup(es: ES, *, prod: bool) -> None:
    # Single-node dev clusters: no replicas for built-in logs-* streams (e.g. the audit stream).
    es.put("/_component_template/logs@custom", {"template": {"settings": {"index.number_of_replicas": 0}}})
    es.call("PUT", "/logs-*/_settings?expand_wildcards=all", {"index.number_of_replicas": 0}, ok=(200, 404))
    es.put("/_cluster/settings", {"persistent": {"indices.lifecycle.poll_interval": "10s"}})
    if prod:
        es.put(
            "/_snapshot/fs-backups",
            {"type": "fs", "settings": {"location": "/usr/share/elasticsearch/snapshots"}},
        )
        es.put(
            "/_slm/policy/nightly",
            {
                "schedule": "0 30 1 * * ?",
                "name": "<nightly-{now/d}>",
                "repository": "fs-backups",
                "config": {"indices": ["*"], "include_global_state": False},
                "retention": {"expire_after": "30d", "min_count": 3, "max_count": 30},
            },
        )


def security_setup(es: ES) -> None:
    es.put("/_security/role/esm_monitor", MONITOR_ROLE)
    es.put("/_security/role/esm_audit_reader", AUDIT_ROLE)
    es.put(
        f"/_security/user/{MONITOR_USER}",
        {
            "password": MONITOR_PASSWORD,
            "roles": ["esm_monitor", "esm_audit_reader"],
            "full_name": "ES Manager (read-only)",
        },
    )
    es.put("/_security/role/esm_sample_reader", SAMPLE_ROLE)
    es.put(
        f"/_security/user/{SAMPLE_USER}",
        {
            "password": SAMPLE_PASSWORD,
            "roles": ["esm_sample_reader"],
            "full_name": "ES Manager (sample documents)",
        },
    )
    es.put(
        "/_security/role/payments_writer",
        {
            "cluster": ["manage_own_api_key"],
            "indices": [{"names": ["logs-payments.*"], "privileges": ["create_doc", "auto_configure"]}],
            "metadata": {"project": "payments"},
        },
    )
    es.put(
        "/_security/role/orders_writer",
        {
            "indices": [{"names": ["orders-*"], "privileges": ["create_doc", "index"]}],
            "metadata": {"project": "orders"},
        },
    )
    es.put(
        "/_security/role/payments_reader",
        {
            "indices": [{"names": ["logs-payments.*"], "privileges": ["read", "view_index_metadata"]}],
            "metadata": {"project": "payments"},
        },
    )
    es.put(
        "/_security/role/catalog_reader",
        {
            "indices": [{"names": ["catalog-*"], "privileges": ["read", "view_index_metadata"]}],
        },
    )
    users = {
        "dev-alice": (["payments_writer", "payments_reader"], "Alice (payments team)"),
        "dev-bob": (["superuser"], "Bob (legacy app owner)"),  # planted: superuser outside the DBA team
        "svc-orders": (["catalog_reader"], "Orders sync service"),
    }
    for username, (roles, full_name) in users.items():
        es.put(
            f"/_security/user/{username}", {"password": USER_PASSWORD, "roles": roles, "full_name": full_name}
        )

    def has_key(name: str) -> bool:
        keys = es.call("GET", f"/_security/api_key?name={name}")["api_keys"]
        return any(not k.get("invalidated") for k in keys)

    if not has_key("payments-ingest"):
        es.as_user("dev-alice").call(
            "POST",
            "/_security/api_key",
            {
                "name": "payments-ingest",
                "expiration": "90d",
                "metadata": {"project": "payments"},
            },
        )
    if not has_key("orders-sync"):  # planted: never expires
        es.call("POST", "/_security/api_key", {"name": "orders-sync", "metadata": {"team": "orders"}})


# ---------------------------------------------------------------- datasets
def payments_logs(es: ES, namespace: str, docs: int) -> None:
    es.put(
        "/_ilm/policy/payments-logs-30d",
        {
            "policy": {
                "phases": {
                    "hot": {"actions": {"rollover": {"max_primary_shard_size": "50gb", "max_age": "1d"}}},
                    "delete": {"min_age": "30d", "actions": {"delete": {}}},
                }
            }
        },
    )
    meta = {"managed_by": "esm", "project": "payments", "request_id": "REQ-2026-0001"}
    es.put(
        "/_component_template/payments-logs@mappings",
        {
            "template": {
                "mappings": {
                    "_meta": meta,
                    "dynamic": "false",
                    "properties": {
                        "@timestamp": {"type": "date"},
                        "message": {"type": "match_only_text"},
                        "log": {"properties": {"level": {"type": "keyword"}}},
                        "service": {"properties": {"name": {"type": "keyword"}}},
                        "http": {
                            "properties": {
                                "request": {"properties": {"method": {"type": "keyword"}}},
                                "response": {"properties": {"status_code": {"type": "long"}}},
                            }
                        },
                        "url": {"properties": {"path": {"type": "keyword"}}},
                        "user": {"properties": {"id": {"type": "keyword"}}},
                        "trace": {"properties": {"id": {"type": "keyword"}}},
                        "event": {"properties": {"duration": {"type": "long"}}},
                    },
                }
            }
        },
    )
    es.put(
        "/_component_template/payments-logs@settings",
        {
            "template": {
                "settings": {
                    "index.mode": "logsdb",
                    "index.lifecycle.name": "payments-logs-30d",
                    "index.number_of_replicas": 0,
                }
            }
        },
    )
    es.put(
        "/_index_template/payments-logs",
        {
            "index_patterns": ["logs-payments.api-*"],
            "data_stream": {},
            "priority": 501,
            "composed_of": ["payments-logs@mappings", "payments-logs@settings"],
            "_meta": meta,
        },
    )
    stream = f"logs-payments.api-{namespace}"
    if es.exists(f"/_data_stream/{stream}"):
        return
    paths = ["/pay", "/refund", "/balance", "/history"]
    batch = []
    for _ in range(docs):
        status = rng.choices([200, 201, 400, 404, 500], weights=[70, 10, 8, 7, 5])[0]
        level = "error" if status >= 500 else "warn" if status >= 400 else "info"
        path = rng.choice(paths)
        batch.append(
            {
                "@timestamp": ago(minutes=rng.uniform(0, 48 * 60)),
                "message": f"{rng.choice(['POST', 'GET'])} {path} completed with {status}",
                "log": {"level": level},
                "service": {"name": "payments-api"},
                "http": {
                    "request": {"method": rng.choice(["GET", "POST"])},
                    "response": {"status_code": status},
                },
                "url": {"path": path},
                "user": {"id": f"u{rng.randint(1, 500):04d}"},
                "trace": {"id": f"{rng.getrandbits(64):016x}"},
                "event": {"duration": rng.randint(3, 900)},
            }
        )
    es.bulk(stream, batch)


def iot_metrics(es: ES) -> None:
    es.put(
        "/_index_template/iot-sensors",
        {
            "index_patterns": ["metrics-iot.sensors-*"],
            "data_stream": {},
            "priority": 501,
            "template": {
                "settings": {
                    "index.mode": "time_series",
                    "index.routing_path": ["sensor.id", "site"],
                    "index.number_of_replicas": 0,
                },
                "mappings": {
                    "properties": {
                        "@timestamp": {"type": "date"},
                        "sensor": {"properties": {"id": {"type": "keyword", "time_series_dimension": True}}},
                        "site": {"type": "keyword", "time_series_dimension": True},
                        "temperature": {"type": "double", "time_series_metric": "gauge"},
                        "humidity": {"type": "double", "time_series_metric": "gauge"},
                        "reading_count": {"type": "long", "time_series_metric": "counter"},
                    }
                },
                "lifecycle": {"data_retention": "30d"},
            },
        },
    )
    stream = "metrics-iot.sensors-prod"
    if es.exists(f"/_data_stream/{stream}"):
        return
    batch = []
    for sensor in range(10):
        site = ["haifa", "tel-aviv", "beer-sheva"][sensor % 3]
        for minute in range(90, 0, -1):
            batch.append(
                {
                    "@timestamp": ago(minutes=minute),
                    "sensor": {"id": f"s-{sensor:03d}"},
                    "site": site,
                    "temperature": round(22 + 4 * math.sin(minute / 15 + sensor) + rng.uniform(-0.5, 0.5), 2),
                    "humidity": round(45 + rng.uniform(-5, 5), 1),
                    "reading_count": (90 - minute) * 6 + sensor,
                }
            )
    es.bulk(stream, batch)


def catalog_products(es: ES) -> None:
    if es.exists("/catalog-products-v1"):
        return
    es.put(
        "/catalog-products-v1",
        {
            "settings": {"number_of_shards": 1, "number_of_replicas": 0},
            "aliases": {"catalog-products": {"is_write_index": True}},
            "mappings": {
                "dynamic": "strict",
                "properties": {
                    "name": {"type": "text", "fields": {"keyword": {"type": "keyword", "ignore_above": 256}}},
                    "description": {"type": "text"},
                    "category": {"type": "keyword"},
                    "brand": {"type": "keyword"},
                    "price": {"type": "scaled_float", "scaling_factor": 100},
                    "in_stock": {"type": "boolean"},
                    "tags": {"type": "keyword"},
                    "updated_at": {"type": "date"},
                },
            },
        },
    )
    categories = ["laptops", "phones", "monitors", "keyboards", "cables"]
    docs = [
        {
            "name": f"{rng.choice(['Pro', 'Air', 'Max', 'Mini'])} {rng.choice(categories)[:-1]} {i}",
            "description": "A dependable product for everyday work.",
            "category": rng.choice(categories),
            "brand": rng.choice(["Acme", "Globex", "Initech"]),
            "price": round(rng.uniform(5, 3000), 2),
            "in_stock": rng.random() > 0.2,
            "tags": rng.sample(["new", "sale", "popular", "refurbished"], 2),
            "updated_at": ago(days=rng.uniform(0, 30)),
        }
        for i in range(400)
    ]
    es.bulk("catalog-products", docs, ids=[f"sku-{i:05d}" for i in range(400)])


def app_legacy_daily(es: ES) -> None:
    """Ten daily indices without ILM; `status` changes from number to text halfway: a mapping conflict."""
    es.put(
        "/_index_template/app-legacy",
        {
            "index_patterns": ["app-legacy-*"],
            "priority": 200,
            "template": {
                "settings": {"number_of_shards": 1, "number_of_replicas": 0},
                "mappings": {"properties": {"@timestamp": {"type": "date"}, "message": {"type": "text"}}},
            },
        },
    )
    for days_back in range(10, 0, -1):
        day = NOW - timedelta(days=days_back)
        index = f"app-legacy-{day:%Y.%m.%d}"
        if es.exists(f"/{index}"):
            continue
        numeric_status = days_back > 5
        docs = [
            {
                "@timestamp": (day + timedelta(minutes=10 * i)).isoformat(),
                "message": f"legacy job {i} finished",
                "status": rng.choice([200, 500]) if numeric_status else rng.choice(["OK", "FAILED"]),
                "host": {"name": f"legacy-{i % 3}"},
            }
            for i in range(50)
        ]
        es.bulk(index, docs, ids=[f"{day:%Y%m%d}-{i}" for i in range(50)])


def orders(es: ES) -> None:
    if es.exists("/orders-prod"):
        return
    es.put(
        "/orders-prod",
        {
            "settings": {"number_of_shards": 2, "number_of_replicas": 0},
            "mappings": {
                "properties": {
                    "order_id": {"type": "keyword"},
                    "customer": {"properties": {"id": {"type": "keyword"}, "email": {"type": "keyword"}}},
                    "amount": {"type": "scaled_float", "scaling_factor": 100},
                    "currency": {"type": "keyword"},
                    "status": {"type": "keyword"},
                    "created_at": {"type": "date"},
                    "items": {
                        "type": "nested",
                        "properties": {
                            "sku": {"type": "keyword"},
                            "qty": {"type": "integer"},
                            "price": {"type": "scaled_float", "scaling_factor": 100},
                        },
                    },
                }
            },
        },
    )
    docs = [
        {
            "order_id": f"ord-{i:06d}",
            "customer": {
                "id": f"c{rng.randint(1, 300):04d}",
                "email": f"customer{rng.randint(1, 300)}@example.local",
            },
            "amount": round(rng.uniform(10, 900), 2),
            "currency": "ILS",
            "status": rng.choice(["new", "paid", "shipped", "cancelled"]),
            "created_at": ago(days=rng.uniform(0, 60)),
            "items": [
                {
                    "sku": f"sku-{rng.randint(0, 399):05d}",
                    "qty": rng.randint(1, 3),
                    "price": round(rng.uniform(5, 300), 2),
                }
                for _ in range(rng.randint(1, 4))
            ],
        }
        for i in range(800)
    ]
    es.bulk("orders-prod", docs, ids=[d["order_id"] for d in docs])


def kb_articles(es: ES) -> None:
    if es.exists("/kb-articles"):
        return
    es.put(
        "/kb-articles",
        {
            "settings": {"number_of_shards": 1, "number_of_replicas": 0},
            "mappings": {
                "properties": {
                    "title": {"type": "text"},
                    "body": {"type": "text"},
                    "lang": {"type": "keyword"},
                    "embedding": {"type": "dense_vector", "dims": 8, "index": True, "similarity": "cosine"},
                }
            },
        },
    )
    docs = []
    for i in range(100):
        vector = [rng.uniform(-1, 1) for _ in range(8)]
        norm = math.sqrt(sum(v * v for v in vector))
        docs.append(
            {
                "title": f"How to fix issue {i}",
                "body": "Steps to diagnose and resolve the issue.",
                "lang": rng.choice(["en", "he"]),
                "embedding": [round(v / norm, 5) for v in vector],
            }
        )
    es.bulk("kb-articles", docs, ids=[f"kb-{i}" for i in range(100)])


def tiny_shards(es: ES) -> None:
    """Planted oversharding: 12 primary shards for 60 tiny documents."""
    if es.exists("/tiny-shards"):
        return
    es.put("/tiny-shards", {"settings": {"number_of_shards": 12, "number_of_replicas": 0}})
    es.bulk(
        "tiny-shards",
        [{"n": i, "@timestamp": ago(hours=i)} for i in range(60)],
        ids=[str(i) for i in range(60)],
    )


def events_dynamic(es: ES) -> None:
    """Planted near-limit mapping: ~850 dynamically mapped fields with a 1000-field limit."""
    if es.exists("/events-dynamic"):
        return
    es.put(
        "/events-dynamic",
        {
            "settings": {
                "number_of_shards": 1,
                "number_of_replicas": 0,
                "index.mapping.total_fields.limit": 1000,
            }
        },
    )
    es.bulk(
        "events-dynamic",
        [{f"attr_{i:03d}": i for i in range(850)} | {"@timestamp": ago(minutes=1)}],
        ids=["wide-1"],
    )


def user_profiles(es: ES) -> None:
    if es.exists("/user-profiles"):
        return
    es.put(
        "/user-profiles",
        {
            "settings": {"number_of_shards": 1, "number_of_replicas": 0},
            "mappings": {
                "properties": {
                    "user_id": {"type": "keyword"},
                    "department": {"type": "keyword"},
                    "role": {"type": "keyword"},
                    "manager_id": {"type": "keyword"},
                }
            },
        },
    )
    docs = [
        {
            "user_id": f"u{i:04d}",
            "department": rng.choice(["finance", "ops", "rnd", "hr"]),
            "role": rng.choice(["engineer", "analyst", "manager"]),
            "manager_id": f"u{rng.randint(0, 20):04d}",
        }
        for i in range(200)
    ]
    es.bulk("user-profiles", docs, ids=[d["user_id"] for d in docs])


def broken_ilm(es: ES) -> None:
    """Planted ILM error: a rollover policy on an index that has no rollover alias."""
    es.put(
        "/_ilm/policy/broken-rollover",
        {"policy": {"phases": {"hot": {"actions": {"rollover": {"max_age": "1d"}}}}}},
    )
    if not es.exists("/broken-ilm-000001"):
        es.put(
            "/broken-ilm-000001",
            {"settings": {"number_of_replicas": 0, "index.lifecycle.name": "broken-rollover"}},
        )


def yellow_demo(es: ES) -> None:
    """Planted yellow health: one replica that a single-node cluster can never assign."""
    if not es.exists("/yellow-demo"):
        es.put("/yellow-demo", {"settings": {"number_of_shards": 1, "number_of_replicas": 1}})
    else:  # planted again if someone "fixed" it
        es.put("/yellow-demo/_settings", {"index.number_of_replicas": 1})


# ---------------------------------------------------------------- activity for the audit trail
def audit_activity(es: ES) -> None:
    alice = es.as_user("dev-alice")
    alice.bulk(
        "logs-payments.api-prod",
        [
            {
                "@timestamp": ago(seconds=5),
                "message": "POST /pay completed with 200",
                "log": {"level": "info"},
                "service": {"name": "payments-api"},
            }
        ],
    )
    alice.call("POST", "/catalog-products/_search", {"size": 1}, ok=(403,))  # access denied
    for _ in range(2):  # failed logins
        es.as_user("dev-alice", "wrong-password").call("GET", "/_security/_authenticate", ok=(401,))
    oldest = f"app-legacy-{NOW - timedelta(days=10):%Y.%m.%d}"
    if es.exists(f"/{oldest}"):
        es.as_user("dev-bob").call("DELETE", f"/{oldest}")  # "who deleted it?" -> dev-bob


def summary(es: ES) -> str:
    rows = es.call("GET", "/_cat/indices?format=json&h=index,docs.count&expand_wildcards=open")
    user_indices = [r for r in rows if not r["index"].startswith(".") or r["index"].startswith(".ds-")]
    docs = sum(int(r["docs.count"] or 0) for r in user_indices)
    health = es.call("GET", "/_cluster/health")["status"]
    version = es.call("GET", "/")["version"]["number"]
    return f"{es.name:7} {version:8} {health:7} {len(user_indices):3} indices {docs:7} docs"


def main() -> None:
    if not CA.exists():
        raise SystemExit("Dev CA not found; run `make dev-up` first.")
    es = {name: ES(name, url) for name, url in CLUSTERS.items()}

    for name, cluster in es.items():
        base_setup(cluster, prod=name.startswith("prod"))
        security_setup(cluster)

    payments_logs(es["prod-a"], "prod", 1500)
    iot_metrics(es["prod-a"])
    catalog_products(es["prod-a"])
    app_legacy_daily(es["prod-a"])

    orders(es["prod-b"])
    catalog_products(es["prod-b"])
    kb_articles(es["prod-b"])
    tiny_shards(es["prod-b"])

    payments_logs(es["test"], "test", 300)
    catalog_products(es["test"])
    yellow_demo(es["test"])

    for telemetry_cluster in ("dev", "prod-a"):
        es[telemetry_cluster].put("/_security/role/esm_telemetry_writer", TELEMETRY_ROLE)
        es[telemetry_cluster].put(
            f"/_security/user/{TELEMETRY_USER}",
            {
                "password": TELEMETRY_PASSWORD,
                "roles": ["esm_telemetry_writer"],
                "full_name": "ES Manager telemetry",
            },
        )
    events_dynamic(es["dev"])
    user_profiles(es["dev"])
    broken_ilm(es["dev"])

    es["prod-a"].call(
        "POST",
        "/_snapshot/fs-backups/seed-snapshot?wait_for_completion=true",
        {"indices": "catalog-products-v1", "include_global_state": False},
        ok=(200, 400),
    )
    audit_activity(es["prod-a"])

    print("cluster version  health  contents")
    for cluster in es.values():
        print(summary(cluster))


# ---------------------------------------------------------------- a day of changes (make evolve)
def evolve_legacy_template(es: ES) -> None:
    """Template v2: status becomes an explicit keyword, trace.id is added and labels.* map to keyword.
    Today's index gets it, plus one field nobody planned (client.addr): mapping history and drift."""
    es.put(
        "/_index_template/app-legacy",
        {
            "index_patterns": ["app-legacy-*"],
            "priority": 200,
            "template": {
                "settings": {"number_of_shards": 1, "number_of_replicas": 0},
                "mappings": {
                    "dynamic_templates": [
                        {
                            "labels_as_keyword": {
                                "path_match": "labels.*",
                                "match_mapping_type": "string",
                                "mapping": {"type": "keyword"},
                            }
                        }
                    ],
                    "properties": {
                        "@timestamp": {"type": "date"},
                        "message": {"type": "text"},
                        "status": {"type": "keyword"},
                        "trace": {"properties": {"id": {"type": "keyword"}}},
                    },
                },
            },
            "_meta": {"version": 2},
        },
    )
    index = f"app-legacy-{NOW:%Y.%m.%d}"
    if es.exists(f"/{index}"):
        return
    docs = [
        {
            "@timestamp": (NOW - timedelta(minutes=5 * i)).isoformat(),
            "message": f"legacy job {i} finished",
            "status": rng.choice(["OK", "FAILED"]),
            "host": {"name": f"legacy-{i % 3}"},
            "trace": {"id": f"{rng.getrandbits(64):016x}"},
            "labels": {"team": "legacy", "env": "prod"},
            "client": {"addr": f"10.0.0.{i % 20}"},
        }
        for i in range(40)
    ]
    es.bulk(index, docs, ids=[f"{NOW:%Y%m%d}-{i}" for i in range(40)])


def evolve_catalog(es: ES) -> None:
    """Changes on a live index: a new field, and a longer ignore_above on name.keyword."""
    es.put(
        "/catalog-products-v1/_mapping",
        {
            "properties": {
                "name": {"type": "text", "fields": {"keyword": {"type": "keyword", "ignore_above": 512}}},
                "discount": {"type": "scaled_float", "scaling_factor": 100},
            }
        },
    )


def evolve_events(es: ES) -> None:
    """120 more dynamically mapped attributes: events-dynamic reaches 97% of its 1000-field limit."""
    properties = es.call("GET", "/events-dynamic/_mapping")["events-dynamic"]["mappings"]["properties"]
    if "attr_969" not in properties:
        doc = {f"attr_{i:03d}": i for i in range(850, 970)} | {"@timestamp": ago(minutes=1)}
        es.bulk("events-dynamic", [doc], ids=["wide-2"])


def evolve_profiles(es: ES) -> None:
    """A document where someone logged a session token by mistake: the sample viewer hides it."""
    doc = {
        "user_id": "u9999",
        "department": "rnd",
        "role": "engineer",
        "session_token": "eyJhbGciOi.demo.only",
    }
    es.bulk("user-profiles", [doc], ids=["u9999"])


SEARCHES: dict[str, dict[str, list[dict[str, Any]]]] = {
    "prod-a": {
        "logs-payments.api-prod": [
            {"query": {"term": {"log.level": "error"}}, "sort": [{"@timestamp": "desc"}]},
            {"aggs": {"codes": {"terms": {"field": "http.response.status_code"}}}},
            {"query": {"range": {"@timestamp": {"gte": "now-1d"}}}},
        ],
        "catalog-products": [
            {"query": {"match": {"name": "pro"}}},
            {"query": {"term": {"category": "laptops"}}, "aggs": {"brands": {"terms": {"field": "brand"}}}},
        ],
        "app-legacy-*": [{"query": {"match": {"message": "finished"}}}],
    },
    "test": {"logs-payments.api-test": [{"query": {"term": {"log.level": "error"}}}]},
    "dev": {
        "events-dynamic": [{"query": {"term": {"attr_001": 1}}}],
        "user-profiles": [
            {"query": {"term": {"department": "rnd"}}, "aggs": {"r": {"terms": {"field": "role"}}}}
        ],
    },
}


def evolve() -> None:
    """What a day of use looks like: template v2 and a new daily index, mapping changes on live indices,
    more dynamic fields, and searches (field usage). Run after the portal has collected once."""
    es = {name: ES(name, url) for name, url in CLUSTERS.items()}
    evolve_legacy_template(es["prod-a"])
    evolve_catalog(es["prod-a"])
    evolve_events(es["dev"])
    evolve_profiles(es["dev"])
    for cluster, targets in SEARCHES.items():
        for index, bodies in targets.items():
            for body in bodies:
                es[cluster].call("POST", f"/{index}/_search", {"size": 1, **body})
    print("Changed: app-legacy template (v2) and today's index, catalog-products-v1 mapping, events-dynamic")
    print("fields; ran searches. The portal shows them after its next collection (mappings within 10 min,")
    print("templates within 15 min, field usage within an hour).")


if __name__ == "__main__":
    evolve() if "--evolve" in sys.argv[1:] else main()
