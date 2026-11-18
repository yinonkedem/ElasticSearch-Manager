"""Save real API answers from the dev clusters as test fixtures (run after `make seed`).

Uses the read-only esm-monitor account, exactly like the collector. Output:
backend/tests/fixtures/es/<cluster>-<version>/<call>.json
"""

import asyncio
import json
from pathlib import Path
from typing import Any

from esm.es import api
from esm.es.client import ClusterConnection, ESClient, ESError

ROOT = Path(__file__).resolve().parent.parent
CA = (ROOT / "deploy" / "compose" / ".dev" / "certs" / "ca" / "ca.crt").read_text()
OUT = ROOT / "backend" / "tests" / "fixtures" / "es"
CLUSTERS = {"prod-a": 9201, "prod-b": 9202, "test": 9203, "dev": 9204}


async def capture(name: str, port: int) -> None:
    conn = ClusterConnection(
        hosts=(f"https://localhost:{port}",),
        username="esm-monitor",
        password="esm-monitor-pass",  # noqa: S106 - dev-only read-only account
        ca_pem=CA,
    )
    async with ESClient(conn) as es:
        info = await api.info(es)
        gates = api.Gates(api.parse_version(info["version"]["number"]))
        folder = OUT / f"{name}-{info['version']['number']}"
        folder.mkdir(parents=True, exist_ok=True)
        versions = await api.index_versions(es)
        names = sorted(versions)
        repos = await api.snapshot_repositories(es)
        calls: dict[str, Any] = {
            "info": info,
            "license": api.license_info(es),
            "authenticate": api.authenticate(es),
            "health": api.cluster_health(es),
            "nodes_info": api.nodes_info(es),
            "nodes_stats": api.nodes_stats(es),
            "cat_allocation": api.cat_allocation(es),
            "cat_indices": api.cat_indices(es),
            "index_stats": api.index_stats(es),
            "index_versions": versions,
            "mappings": api.get_mappings(es, names),
            "settings": api.get_settings(es, names),
            "cat_aliases": api.cat_aliases(es),
            "data_streams": api.data_streams(es),
            "data_stream_stats": api.data_stream_stats(es),
            "ilm_explain": api.ilm_explain(es),
            "dsl_explain": api.data_stream_lifecycle_explain(es),
            "index_templates": api.index_templates(es),
            "component_templates": api.component_templates(es),
            "legacy_templates": api.legacy_templates(es),
            "ilm_policies": api.ilm_policies(es),
            "cluster_settings": api.cluster_settings(es),
            "slm_policies": api.slm_policies(es),
            "snapshot_repositories": repos,
            "snapshots": {repo: api.recent_snapshots(es, repo, gates) for repo in repos},
            "users": api.security_users(es),
            "roles": api.security_roles(es),
            "role_mappings": api.security_role_mappings(es),
            "api_keys": api.security_api_keys(es, gates),
            "capabilities": api.probe_capabilities(es),
        }
        for key, value in calls.items():
            try:
                if isinstance(value, dict) and value and all(asyncio.iscoroutine(v) for v in value.values()):
                    value = {k: await v for k, v in value.items()}
                elif asyncio.iscoroutine(value):
                    value = await value
            except ESError as exc:
                value = {"__error__": {"status": exc.status, "type": exc.error_type, "reason": exc.reason}}
            (folder / f"{key}.json").write_text(json.dumps(value, indent=1, sort_keys=True) + "\n")
        print(f"{folder.relative_to(ROOT)}: {len(calls)} calls, {len(names)} indices")


# Audit log streams in the dev stack: raw JSON lines on prod-a (Filebeat without the module), and ECS fields
# from Filebeat's elasticsearch module on dev. Field names differ, so each has its own queries.
AUDIT_STREAMS = {
    "raw": ("prod-a", "", "action", "request.id"),
    "ecs": ("dev", "elasticsearch.audit.", "elasticsearch.audit.action", "elasticsearch.audit.request.id"),
}
# Shipper details that only make fixtures bigger.
AUDIT_DROP = ("agent", "ecs", "input", "log", "fileset", "service")


async def capture_audit(kind: str) -> None:
    """A varied sample of real audit events: one per action and event type, the seeded people, every
    security change, and the other events of the same requests."""
    cluster, prefix, action_field, request_field = AUDIT_STREAMS[kind]
    conn = ClusterConnection(
        hosts=(f"https://localhost:{CLUSTERS[cluster]}",),
        username="esm-monitor",
        password="esm-monitor-pass",  # noqa: S106 - dev-only read-only account
        ca_pem=CA,
    )
    stream = "logs-elasticsearch.audit-*"
    layer = "event.type" if kind == "raw" else "elasticsearch.audit.layer"
    queries: list[dict[str, Any]] = [
        {"size": 200, "collapse": {"field": action_field}},
        {"size": 30, "collapse": {"field": "event.action"}},
        {"size": 20, "query": {"terms": {"user.name": ["dev-bob", "dev-alice"]}}},
        {"size": 30, "query": {"term": {layer: "security_config_change"}}},
        {"size": 10, "query": {"term": {f"{prefix}authentication.type": "API_KEY"}}},
    ]
    hits: dict[str, dict[str, Any]] = {}
    async with ESClient(conn) as es:
        for query in queries:
            result = await es.post(f"/{stream}/_search", {"sort": [{"@timestamp": "desc"}], **query})
            for hit in result["hits"]["hits"]:
                hits[hit["_id"]] = hit
        # The other events of each request (a security change names its author only on the transport event).
        requests = sorted(
            {
                str(value)
                for hit in hits.values()
                if (value := _dotted(hit["_source"], request_field))
                and (
                    _dotted(hit["_source"], "event.action") != "access_granted"
                    or _dotted(hit["_source"], "user.name") in ("dev-bob", "dev-alice")
                )
            }
        )
        for chunk in range(0, len(requests), 100):
            query = {"size": 500, "query": {"terms": {request_field: requests[chunk : chunk + 100]}}}
            result = await es.post(f"/{stream}/_search", query)
            for hit in result["hits"]["hits"]:
                hits[hit["_id"]] = hit
    events = []
    for hit in sorted(hits.values(), key=lambda h: (h["_source"].get("@timestamp", ""), h["_id"])):
        source = {k: v for k, v in hit["_source"].items() if k not in AUDIT_DROP}
        events.append({"_index": hit["_index"], "_id": hit["_id"], "_source": source})
    folder = OUT.parent / "audit"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{kind}-{cluster}.json"
    target.write_text(json.dumps(events, indent=1, sort_keys=True) + "\n")
    print(f"{target.relative_to(ROOT)}: {len(events)} events")


def _dotted(doc: dict[str, Any], path: str) -> Any:
    if path in doc:
        return doc[path]
    node: Any = doc
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


async def main() -> None:
    for name, port in CLUSTERS.items():
        await capture(name, port)
    for kind in AUDIT_STREAMS:
        await capture_audit(kind)


if __name__ == "__main__":
    asyncio.run(main())
