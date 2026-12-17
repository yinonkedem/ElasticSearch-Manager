"""What else works with a cluster, from the Elasticsearch API alone (Components scan): the servers that
connect to it (Logstash, Beats, Kibana...), the Beats that send it data and from where, its LLMs and models.

The portal never logs in to the servers, so a Beat that is installed but sends nothing is not seen. Each piece
says where it comes from, so the page can say how sure it is.
"""

import re
from datetime import UTC, datetime
from typing import Any

# The portal's own connections, and the cluster's own health checks.
OWN_AGENTS = ("es-manager/",)
BEATS = ("filebeat", "metricbeat", "auditbeat", "packetbeat", "heartbeat", "winlogbeat", "journalbeat")
# agent.type in the data: Beats by name, Elastic Agent's own data as "elastic-agent".
NAMED_VERSION = re.compile(r"^([A-Za-z][\w.-]*)/(\d+\.\d+\.\d+)")
BEAT_INDEX = re.compile(r"^(?:\.ds-)?(" + "|".join(BEATS) + r")-(\d+\.\d+\.\d+)")
MONITORING_INDEX = re.compile(r"^(?:\.ds-)?\.monitoring-(es|kibana|logstash|beats|ent-search)-")
# Models that every cluster has: not a sign that anyone uses machine learning.
BUILT_IN_MODELS = {"lang_ident_model_1"}
LLM_TASKS = {"completion", "chat_completion"}
EMBEDDING_TASKS = {"text_embedding", "sparse_embedding"}


def client_kind(agent: str | None, opaque_id: str | None = None) -> tuple[str, str | None]:
    """What a connection is, from its User-Agent: (kind, version). Beats 8 and 9 say only "beats"."""
    agent = (agent or "").strip()
    opaque = (opaque_id or "").lower()
    lower = agent.lower()
    named = NAMED_VERSION.match(agent)
    version = named[2] if named else None
    if lower.startswith(OWN_AGENTS):
        return "es-manager", version
    if lower.startswith("logstash"):
        return "logstash", version
    if lower == "beats" or (lower.startswith("elastic-") and "beat" in lower.split("/")[0]):
        name = lower.split("/")[0].removeprefix("elastic-")
        return (name if name in BEATS else "beats"), version
    if lower.startswith(("elastic-agent", "fleet-server")):
        return "elastic-agent", version
    if lower.startswith("kibana") or "kibana" in opaque:
        return "kibana", version
    if lower.startswith("curl/"):
        return "curl", version
    return "other", version


def ip_of(remote_address: str | None) -> str:
    """'172.18.0.7:53664' -> '172.18.0.7'; '[::1]:49402' -> '::1'."""
    address = remote_address or ""
    if address.startswith("["):
        return address[1 : address.find("]")] if "]" in address else address.strip("[]")
    return address.rsplit(":", 1)[0] if address.count(":") == 1 else address


def connections(nodes: dict[str, Any]) -> list[dict[str, Any]]:
    """One line per program and address: which nodes it talks to, how many requests, when last seen.
    The portal's own connections and the nodes' local health checks (curl on localhost) are left out."""
    seen: dict[tuple[str, str, str], dict[str, Any]] = {}
    for node in nodes.values():
        node_name = node.get("name", "")
        for client in (node.get("http") or {}).get("clients") or []:
            kind, version = client_kind(client.get("agent"), client.get("x_opaque_id"))
            ip = ip_of(client.get("remote_address"))
            if kind == "es-manager" or (kind == "curl" and ip in ("127.0.0.1", "::1")):
                continue
            agent = (client.get("agent") or "").split(" ")[0][:80]
            key = (ip, kind, agent)
            last = max(
                client.get("last_request_time_millis") or 0,
                client.get("closed_time_millis") or 0,
                client.get("opened_time_millis") or 0,
            )
            entry = seen.setdefault(
                key,
                {
                    "ip": ip,
                    "kind": kind,
                    "agent": agent,
                    "version": version,
                    "nodes": [],
                    "requests": 0,
                    "last": 0,
                },
            )
            if node_name and node_name not in entry["nodes"]:
                entry["nodes"].append(node_name)
            entry["requests"] += client.get("request_count") or 0
            entry["last"] = max(entry["last"], last)
            entry["open"] = entry.get("open", False) or not client.get("closed_time_millis")
    for entry in seen.values():
        last = entry["last"]
        entry["last"] = datetime.fromtimestamp(last / 1000, UTC).isoformat() if last else None
    return sorted(seen.values(), key=lambda e: (e["kind"], e["ip"]))


def from_names(names: dict[str, list[str]]) -> dict[str, Any]:
    """What the index and data stream names tell: Beats with their versions, Logstash's default indices, stack
    monitoring of each product, Kibana, Fleet, Elastic Agent data streams."""
    beats: dict[str, set[str]] = {}
    monitoring: set[str] = set()
    found = {"logstash_indices": 0, "kibana": False, "fleet": False, "agent_streams": 0}
    for name in [*names.get("data_streams", []), *names.get("indices", [])]:
        if match := BEAT_INDEX.match(name):
            beats.setdefault(match[1], set()).add(match[2])
        elif match := MONITORING_INDEX.match(name):
            monitoring.add(match[1])
        elif name.startswith("logstash-"):
            found["logstash_indices"] += 1
        elif name.startswith(".kibana"):
            found["kibana"] = True
        elif name.startswith(".fleet-agents"):
            found["fleet"] = True
    # logs-<dataset>-<namespace> and metrics-...: Elastic Agent's (or a Beat's) data streams.
    found["agent_streams"] = sum(
        1 for name in names.get("data_streams", []) if re.match(r"^(logs|metrics)-[^-]+-[^-]+$", name)
    )
    return {
        "beats": {beat: sorted(versions) for beat, versions in sorted(beats.items())},
        "monitoring": sorted(monitoring),
        **found,
    }


def _bucket_keys(aggregation: dict[str, Any] | None) -> list[str]:
    return [str(b["key"]) for b in (aggregation or {}).get("buckets", [])]


def from_activity(answer: dict[str, Any]) -> list[dict[str, Any]]:
    """The servers that sent data, each with its Beats (or Elastic Agent), their versions and the OS."""
    servers = []
    for host in (answer.get("aggregations") or {}).get("hosts", {}).get("buckets", []):
        agents = [
            {
                "type": agent["key"],
                "versions": _bucket_keys(agent.get("versions")),
                "last": (agent.get("last") or {}).get("value_as_string"),
                "documents": agent.get("doc_count", 0),
            }
            for agent in host.get("agents", {}).get("buckets", [])
        ]
        os = " ".join(_bucket_keys(host.get("os_name"))[:1] + _bucket_keys(host.get("os_version"))[:1])
        servers.append({"host": host["key"], "os": os or None, "agents": agents})
    return servers


def model_kind(task: str | None) -> str:
    if task in LLM_TASKS:
        return "llm"
    if task in EMBEDDING_TASKS:
        return "embedding"
    if task == "rerank":
        return "rerank"
    return "other"


def from_inference(endpoints: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The inference endpoints, without anything secret (Elasticsearch never returns API keys anyway)."""
    out = []
    for endpoint in endpoints:
        settings = endpoint.get("service_settings") or {}
        out.append(
            {
                "id": endpoint.get("inference_id"),
                "kind": model_kind(endpoint.get("task_type")),
                "task": endpoint.get("task_type"),
                "service": endpoint.get("service"),
                "model": settings.get("model_id") or settings.get("model") or settings.get("deployment_id"),
                "url": settings.get("url"),
                # Elasticsearch's own preconfigured endpoints (.elser-2-elasticsearch...): always there.
                "built_in": str(endpoint.get("inference_id") or "").startswith("."),
            }
        )
    return sorted(out, key=lambda e: (e["built_in"], e["kind"], e["id"] or ""))


def from_models(stats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for model in stats:
        if model.get("model_id") in BUILT_IN_MODELS:
            continue
        deployment = model.get("deployment_stats") or {}
        out.append(
            {
                "id": model.get("model_id"),
                "state": deployment.get("state") or "not deployed",
                "allocations": deployment.get("number_of_allocations"),
            }
        )
    return sorted(out, key=lambda m: m["id"] or "")


def _names(*values: str | None) -> set[str]:
    """A server's names, to match a host name in the data with a node: full and short, lower case."""
    out: set[str] = set()
    for value in values:
        if value:
            out.add(value.lower())
            out.add(value.lower().split(".")[0])
    return out


def servers(nodes: list[dict[str, Any]], components: dict[str, Any]) -> list[dict[str, Any]]:
    """Every server the scan saw: the cluster's nodes first, then the other servers that connect to it or send
    it data. Matched by IP address (connections) or by host name (data); a server seen once by address and
    once by name shows twice, as nothing links the two."""
    rows: list[dict[str, Any]] = []
    by_ip: dict[str, dict[str, Any]] = {}
    by_name: dict[str, dict[str, Any]] = {}
    row: dict[str, Any] | None
    for node in nodes:
        row = {
            "name": node.get("name"),
            "ip": node.get("ip"),
            "node": {
                "name": node.get("name"),
                "version": node.get("version"),
                "roles": node.get("roles") or [],
                "left": node.get("left_at") is not None,
            },
            "os": node.get("os"),
            "components": [],
        }
        rows.append(row)
        if node.get("ip"):
            by_ip[node["ip"]] = row
        for name in _names(node.get("name"), node.get("host")):
            by_name.setdefault(name, row)
    for connection in components.get("connections") or []:
        if connection["kind"] in ("curl", "other"):
            continue
        row = by_ip.get(connection["ip"])
        if row is None:
            row = {"name": None, "ip": connection["ip"], "node": None, "os": None, "components": []}
            rows.append(row)
            by_ip[connection["ip"]] = row
        row["components"].append(
            {
                "kind": connection["kind"],
                "version": connection.get("version"),
                "how": "connects",
                "last": connection.get("last"),
                "detail": ", ".join(sorted(connection.get("nodes") or [])) or None,
            }
        )
    for host in (components.get("activity") or {}).get("servers") or []:
        row = next((by_name[n] for n in _names(host["host"]) if n in by_name), None)
        if row is None:
            row = {"name": host["host"], "ip": None, "node": None, "os": None, "components": []}
            rows.append(row)
            for name in _names(host["host"]):
                by_name.setdefault(name, row)
        row["os"] = row["os"] or host.get("os")
        for agent in host.get("agents") or []:
            row["components"].append(
                {
                    "kind": agent["type"],
                    "version": ", ".join(agent.get("versions") or []) or None,
                    "how": "sends data",
                    "last": agent.get("last"),
                    "detail": None,
                }
            )
    return rows
