"""Every Elasticsearch call ES Manager makes for collection. All are read-only, and use filter_path
so that answers stay small even on clusters with thousands of indices."""

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from esm.es.client import ESClient, ESError, quote_names
from esm.i18n import N_, t

Version = tuple[int, int, int]


def parse_version(text: str) -> Version:
    match = re.match(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return (int(match[1]), int(match[2]), int(match[3])) if match else (0, 0, 0)


@dataclass(frozen=True)
class Gates:
    """Features that depend on the Elasticsearch version."""

    version: Version

    @property
    def known(self) -> bool:
        return self.version != (0, 0, 0)

    def since(self, version: Version) -> bool:
        """Has the feature added in `version` (unknown version: assume a recent cluster)."""
        return not self.known or self.version >= version

    @property
    def field_usage(self) -> bool:  # _field_usage_stats (7.15)
        return self.since((7, 15, 0))

    @property
    def hidden_indices(self) -> bool:  # expand_wildcards=hidden, and expand_wildcards on _cat (7.7)
        return self.since((7, 7, 0))

    @property
    def composable_templates(self) -> bool:  # _index_template, _component_template (7.8)
        return self.since((7, 8, 0))

    @property
    def data_streams(self) -> bool:  # data streams and _resolve/index (7.9)
        return self.since((7, 9, 0))

    @property
    def trained_models(self) -> bool:  # _ml/trained_models/_stats (7.10)
        return self.since((7, 10, 0))

    @property
    def data_stream_lifecycle(self) -> bool:  # explain API for data stream lifecycle
        return self.version >= (8, 11, 0)

    @property
    def query_api_keys(self) -> bool:
        return self.version >= (7, 15, 0)

    @property
    def snapshot_sort(self) -> bool:
        return self.version >= (7, 14, 0)


RECENT = Gates((0, 0, 0))


def security_off(exc: ESError) -> bool:
    """The answer of a security API on a cluster without security (7.x basic: "Security must be explicitly
    enabled when using a [basic] license", later "Security is not enabled", or "disabled")."""
    reason = exc.reason.lower()
    return "security" in reason and any(
        w in reason for w in ("disabled", "not enabled", "explicitly enabled")
    )


def _fields(prefix: str, names: list[str]) -> str:
    return ",".join(f"{prefix}.{name}" for name in names)


async def get_or_empty(es: ESClient, path: str, **params: Any) -> Any:
    """GET that treats 404 as 'nothing configured' (some APIs answer 404 for an empty list)."""
    try:
        return await es.get(path, **params) or {}
    except ESError as exc:
        if exc.status == 404:
            return {}
        raise


# ---------------------------------------------------------------- identity and health (monitor)
async def info(es: ESClient) -> dict[str, Any]:
    result: dict[str, Any] = await es.get("/")
    return result


async def license_info(es: ESClient) -> dict[str, Any]:
    result: dict[str, Any] = (await get_or_empty(es, "/_license")).get("license", {})
    return result


async def authenticate(es: ESClient) -> dict[str, Any]:
    result: dict[str, Any] = await es.get("/_security/_authenticate")
    return result


async def cluster_health(es: ESClient) -> dict[str, Any]:
    result: dict[str, Any] = await es.get("/_cluster/health")
    return result


async def pending_tasks_count(es: ESClient) -> int:
    data = await es.get("/_cluster/pending_tasks", filter_path="tasks.insert_order")
    return len((data or {}).get("tasks", []))


NODE_INFO = _fields(
    "nodes.*",
    [
        "name",
        "host",
        "ip",
        "version",
        "roles",
        "attributes",
        "os.pretty_name",
        "os.available_processors",
        "jvm.version",
        "jvm.mem.heap_max_in_bytes",
    ],
)


async def nodes_info(es: ESClient) -> dict[str, Any]:
    result: dict[str, Any] = (await es.get("/_nodes", filter_path=NODE_INFO)).get("nodes", {})
    return result


NODE_STATS = _fields(
    "nodes.*",
    [
        "name",
        "timestamp",
        "jvm.uptime_in_millis",
        "jvm.mem.heap_used_percent",
        "jvm.mem.heap_used_in_bytes",
        "jvm.mem.heap_max_in_bytes",
        "os.cpu.percent",
        "os.cpu.load_average.1m",
        "os.mem.used_percent",
        "process.cpu.percent",
        "fs.total.total_in_bytes",
        "fs.total.available_in_bytes",
        "thread_pool.write.rejected",
        "thread_pool.write.queue",
        "thread_pool.search.rejected",
        "thread_pool.search.queue",
        "breakers.*.tripped",
        "indices.docs.count",
        "indices.store.size_in_bytes",
        "indices.indexing.index_total",
        "indices.search.query_total",
    ],
)


async def nodes_stats(es: ESClient) -> dict[str, Any]:
    data = await es.get("/_nodes/stats/jvm,os,fs,process,thread_pool,breaker,indices", filter_path=NODE_STATS)
    result: dict[str, Any] = data.get("nodes", {})
    return result


async def cat_allocation(es: ESClient) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = await es.get(
        "/_cat/allocation",
        format="json",
        bytes="b",
        h="node,shards,disk.indices,disk.used,disk.avail,disk.total,disk.percent",
    )
    return result


# ---------------------------------------------------------------- indices (monitor, view_index_metadata)
CAT_INDICES_COLUMNS = (
    "health,status,index,uuid,pri,rep,docs.count,docs.deleted,store.size,pri.store.size,creation.date"
)


def _cat_wildcards(gates: Gates) -> dict[str, str]:
    # Before 7.7 _cat has no expand_wildcards (and shows closed indices anyway).
    return {"expand_wildcards": "all"} if gates.hidden_indices else {}


async def cat_indices(es: ESClient, gates: Gates = RECENT) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = await es.get(
        "/_cat/indices", format="json", bytes="b", h=CAT_INDICES_COLUMNS, **_cat_wildcards(gates)
    )
    return result


INDEX_STATS = ",".join(
    [
        "_all.primaries.indexing.index_total",
        "_all.total.search.query_total",
        "_all.total.search.query_time_in_millis",
        "indices.*.uuid",
        "indices.*.primaries.indexing.index_total",
        "indices.*.primaries.segments.count",
        "indices.*.total.search.query_total",
        "indices.*.total.search.query_time_in_millis",
    ]
)


async def index_stats(es: ESClient, gates: Gates = RECENT) -> dict[str, Any]:
    result: dict[str, Any] = await es.get(
        "/_stats/indexing,search,segments",
        level="indices",
        expand_wildcards="open,hidden" if gates.hidden_indices else "open",
        filter_path=INDEX_STATS,
    )
    return result


INDEX_VERSIONS = _fields(
    "metadata.indices.*",
    [
        "state",
        "mapping_version",
        "settings_version",
        "aliases_version",
        "settings.index.uuid",
        "settings.index.creation_date",
        "system",
    ],
)


async def index_versions(es: ESClient) -> dict[str, Any]:
    """Per index: uuid, open/close and the counters that change whenever mapping/settings/aliases change.
    Cheap way to know which indices need their mapping fetched again."""
    data = await es.get("/_cluster/state/metadata", filter_path=INDEX_VERSIONS)
    result: dict[str, Any] = (data or {}).get("metadata", {}).get("indices", {})
    return result


def batches(names: list[str], max_url_chars: int = 3000) -> list[list[str]]:
    """Split index names so each request URL stays short."""
    out: list[list[str]] = []
    current: list[str] = []
    length = 0
    for name in names:
        size = len(quote(name, safe="")) + 1
        if current and length + size > max_url_chars:
            out.append(current)
            current, length = [], 0
        current.append(name)
        length += size
    if current:
        out.append(current)
    return out


async def get_mappings(es: ESClient, names: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for batch in batches(names):
        out.update(
            await es.get(f"/{quote_names(batch)}/_mapping", expand_wildcards="all", ignore_unavailable=True)
        )
    return out


async def get_settings(es: ESClient, names: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for batch in batches(names):
        out.update(
            await es.get(
                f"/{quote_names(batch)}/_settings",
                flat_settings=True,
                expand_wildcards="all",
                ignore_unavailable=True,
            )
        )
    return out


async def count_documents(es: ESClient, name: str) -> int:
    """Top-level document count (cat/stats counts include hidden nested documents)."""
    data = await es.get(f"/{quote(name, safe='')}/_count", expand_wildcards="all", ignore_unavailable=True)
    return int(data.get("count", 0))


FIELD_USAGE = ",".join(
    f"*.shards.{part}"
    for part in (
        "tracking_started_at_millis",
        "stats.fields.*.any",
        "stats.fields.*.inverted_index.terms",
        "stats.fields.*.doc_values",
        "stats.fields.*.points",
        "stats.fields.*.stored_fields",
        "stats.fields.*.knn_vectors",
    )
)


async def field_usage(es: ESClient, names: list[str]) -> dict[str, Any]:
    """Per index and shard: how many searches touched each field since the shard started (monitor)."""
    out: dict[str, Any] = {}
    for batch in batches(names):
        data = await es.get(
            f"/{quote_names(batch)}/_field_usage_stats", ignore_unavailable=True, filter_path=FIELD_USAGE
        )
        out.update({name: body for name, body in (data or {}).items() if name != "_shards"})
    return out


async def disk_usage(es: ESClient, name: str) -> dict[str, Any]:
    """Disk space per field of one index. Reads the whole index: run on demand only (optional privilege
    indices:admin/analyze_disk_usage). flush=false keeps it read-only."""
    result: dict[str, Any] = await es.post(
        f"/{quote(name, safe='')}/_disk_usage", run_expensive_tasks=True, flush=False
    )
    return result


SAMPLE_FIELDS = "hits.hits._index,hits.hits._id,hits.hits._source,timed_out"


async def search_samples(es: ESClient, name: str, body: dict[str, Any]) -> dict[str, Any]:
    """A few documents of one index, for the sample viewer (needs read on that index)."""
    result: dict[str, Any] = await es.post(
        f"/{quote(name, safe='')}/_search", body, filter_path=SAMPLE_FIELDS
    )
    return result


async def cat_aliases(es: ESClient, gates: Gates = RECENT) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = await es.get(
        "/_cat/aliases", format="json", h="alias,index,is_write_index,filter", **_cat_wildcards(gates)
    )
    return result


async def data_streams(es: ESClient) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = (await get_or_empty(es, "/_data_stream", expand_wildcards="all")).get(
        "data_streams", []
    )
    return result


async def data_stream_stats(es: ESClient) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = (
        await get_or_empty(es, "/_data_stream/_stats", expand_wildcards="all")
    ).get("data_streams", [])
    return result


ILM_EXPLAIN = _fields(
    "indices.*",
    [
        "index",
        "policy",
        "phase",
        "action",
        "step",
        "failed_step",
        "step_info.type",
        "step_info.reason",
        "is_auto_retryable_error",
        "failed_step_retry_count",
    ],
)


async def ilm_explain(es: ESClient) -> dict[str, Any]:
    # ".*" too: wildcards match hidden indices (like .ds-* backing indices) only if they start with a dot.
    data = await get_or_empty(es, "/*,.*/_ilm/explain", only_managed=True, filter_path=ILM_EXPLAIN)
    result: dict[str, Any] = data.get("indices", {})
    return result


async def data_stream_lifecycle_explain(es: ESClient) -> dict[str, Any]:
    data = await get_or_empty(
        es,
        "/.ds-*/_lifecycle/explain",
        filter_path="indices.*.index,indices.*.managed_by_lifecycle,indices.*.error",
    )
    result: dict[str, Any] = data.get("indices", {})
    return result


# ---------------------------------------------------------------- configuration objects
async def index_templates(es: ESClient) -> dict[str, Any]:
    data = await get_or_empty(es, "/_index_template")
    return {t["name"]: t["index_template"] for t in data.get("index_templates", [])}


async def component_templates(es: ESClient) -> dict[str, Any]:
    data = await get_or_empty(es, "/_component_template")
    return {t["name"]: t["component_template"] for t in data.get("component_templates", [])}


async def legacy_templates(es: ESClient) -> dict[str, Any]:
    result: dict[str, Any] = await get_or_empty(es, "/_template")
    return result


async def ilm_policies(es: ESClient) -> dict[str, Any]:
    result: dict[str, Any] = await get_or_empty(es, "/_ilm/policy")
    return result


async def ingest_pipelines(es: ESClient) -> dict[str, Any]:
    result: dict[str, Any] = await get_or_empty(es, "/_ingest/pipeline")
    return result


async def cluster_settings(es: ESClient) -> dict[str, Any]:
    result: dict[str, Any] = await es.get("/_cluster/settings", flat_settings=True)
    return result


async def slm_policies(es: ESClient) -> dict[str, Any]:
    result: dict[str, Any] = await get_or_empty(es, "/_slm/policy")
    return result


async def snapshot_repositories(es: ESClient) -> dict[str, Any]:
    result: dict[str, Any] = await get_or_empty(es, "/_snapshot")
    return result


async def recent_snapshots(
    es: ESClient, repository: str, gates: Gates, size: int = 10
) -> list[dict[str, Any]]:
    params: dict[str, Any] = (
        {"sort": "start_time", "order": "desc", "size": size} if gates.snapshot_sort else {}
    )
    data = await get_or_empty(es, f"/_snapshot/{quote(repository, safe='')}/*", **params)
    snapshots: list[dict[str, Any]] = data.get("snapshots", [])
    return snapshots[:size]


async def security_users(es: ESClient) -> dict[str, Any]:
    result: dict[str, Any] = await get_or_empty(es, "/_security/user")
    return result


async def security_roles(es: ESClient) -> dict[str, Any]:
    result: dict[str, Any] = await get_or_empty(es, "/_security/role")
    return result


async def security_role_mappings(es: ESClient) -> dict[str, Any]:
    result: dict[str, Any] = await get_or_empty(es, "/_security/role_mapping")
    return result


async def security_api_keys(es: ESClient, gates: Gates) -> list[dict[str, Any]]:
    """Active API keys (their secret values are never returned by Elasticsearch)."""
    if gates.query_api_keys:
        data = await es.post(
            "/_security/_query/api_key",
            {"size": 1000, "query": {"term": {"invalidated": False}}, "sort": ["creation"]},
        )
    else:
        data = await get_or_empty(es, "/_security/api_key")
    return [k for k in data.get("api_keys", []) if not k.get("invalidated")]


async def unassigned_shards(es: ESClient) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = await es.get(
        "/_cat/shards",
        format="json",
        h="index,shard,prirep,state,unassigned.reason,unassigned.for",
    )
    return [r for r in rows if r.get("state") != "STARTED"]


async def allocation_explain(es: ESClient) -> dict[str, Any]:
    """Why the first unassigned shard is not allocated."""
    result: dict[str, Any] = await es.post(
        "/_cluster/allocation/explain",
        filter_path="index,shard,primary,current_state,unassigned_info.reason,"
        "can_allocate,allocate_explanation,node_allocation_decisions.node_name,"
        "node_allocation_decisions.deciders.decider,node_allocation_decisions.deciders.explanation",
    )
    return result


# ---------------------------------------------------------------- components (Components scan)
# What else works with the cluster: who connects (Logstash, Beats, Kibana), which Beats send data, which LLMs
# and models it uses. Every call is small; the data search only counts, and only if the account may.
HTTP_CLIENTS = _fields(
    "nodes.*",
    [
        "name",
        "http.clients.agent",
        "http.clients.remote_address",
        "http.clients.x_opaque_id",
        "http.clients.opened_time_millis",
        "http.clients.closed_time_millis",
        "http.clients.last_request_time_millis",
        "http.clients.request_count",
    ],
)
# Index and data stream names that tell what writes to the cluster (Beats with their version, Logstash,
# stack monitoring, Kibana, Fleet).
COMPONENT_NAMES = (
    "filebeat-*,metricbeat-*,auditbeat-*,packetbeat-*,heartbeat-*,winlogbeat-*,logstash-*,"
    ".monitoring-*,.kibana*,.fleet-agents*,logs-*,metrics-*"
)
BEATS_DATA = [
    "filebeat-*",
    "metricbeat-*",
    "auditbeat-*",
    "packetbeat-*",
    "heartbeat-*",
    "winlogbeat-*",
    "logs-*",
    "metrics-*",
]
TRAINED_MODELS = _fields(
    "trained_model_stats",
    ["model_id", "deployment_stats.state", "deployment_stats.number_of_allocations"],
)


async def http_clients(es: ESClient) -> dict[str, Any]:
    """Each node's HTTP clients: the open ones and those closed in the last minutes (Elasticsearch 7.13+)."""
    result: dict[str, Any] = (await es.get("/_nodes/stats/http", filter_path=HTTP_CLIENTS)).get("nodes", {})
    return result


async def component_names(es: ESClient, gates: Gates = RECENT) -> dict[str, Any]:
    if not gates.data_streams:  # no _resolve/index before 7.9, and no data streams either
        rows = await get_or_empty(es, f"/_cat/indices/{COMPONENT_NAMES}", format="json", h="index")
        return {"indices": [r["index"] for r in rows or []], "data_streams": []}
    data = await get_or_empty(
        es,
        f"/_resolve/index/{COMPONENT_NAMES}",
        expand_wildcards="all",
        filter_path="indices.name,data_streams.name",
    )
    return {
        "indices": [i["name"] for i in data.get("indices", [])],
        "data_streams": [d["name"] for d in data.get("data_streams", [])],
    }


async def inference_endpoints(es: ESClient) -> list[dict[str, Any]]:
    """The cluster's inference endpoints (Elasticsearch 8.11+): the LLMs and embedding models it calls."""
    result: list[dict[str, Any]] = (await get_or_empty(es, "/_inference/_all")).get("endpoints", [])
    return result


async def trained_models(es: ESClient) -> list[dict[str, Any]]:
    """Models loaded in the cluster's machine learning nodes (E5, ELSER...)."""
    data = await get_or_empty(es, "/_ml/trained_models/_stats", size=200, filter_path=TRAINED_MODELS)
    result: list[dict[str, Any]] = data.get("trained_model_stats", [])
    return result


async def readable(es: ESClient, patterns: list[str]) -> list[str]:
    """The patterns this account may read. Needed before a wildcard search: Elasticsearch leaves out indices
    the account may not read, so the search would answer "nothing" instead of "not allowed"."""
    try:
        data = await es.post(
            "/_security/user/_has_privileges", {"index": [{"names": patterns, "privileges": ["read"]}]}
        )
    except ESError as exc:
        if security_off(exc):
            return patterns  # no security: everything is allowed
        raise
    granted = (data or {}).get("index") or {}
    return [p for p in patterns if (granted.get(p) or {}).get("read")]


async def beats_activity(es: ESClient, since: str, patterns: list[str]) -> dict[str, Any]:
    """Which servers sent data with which Beat or Elastic Agent since `since` (for example now-1h): counts
    only. Needs read on the Beats indices: deploy/es-setup, esm_components_reader (only these fields)."""
    body = {
        "size": 0,
        "track_total_hits": False,
        "timeout": "20s",
        "query": {"bool": {"filter": [{"range": {"@timestamp": {"gte": since}}}]}},
        "aggs": {
            "hosts": {
                "terms": {"field": "host.name", "size": 1000},
                "aggs": {
                    "agents": {
                        "terms": {"field": "agent.type", "size": 10},
                        "aggs": {
                            "versions": {"terms": {"field": "agent.version", "size": 3}},
                            "last": {"max": {"field": "@timestamp"}},
                        },
                    },
                    "os_name": {"terms": {"field": "host.os.name", "size": 1}},
                    "os_version": {"terms": {"field": "host.os.version", "size": 1}},
                },
            }
        },
    }
    result: dict[str, Any] = await es.post(
        f"/{','.join(patterns)}/_search", body, ignore_unavailable="true", allow_no_indices="true"
    )
    return result


# ---------------------------------------------------------------- what this connection may read
@dataclass(frozen=True)
class Capability:
    key: str
    label: str
    privileges: str  # what to grant, for the setup guide
    probes: tuple[tuple[str, dict[str, Any]], ...]


CAPABILITIES: tuple[Capability, ...] = (
    Capability(
        "health",
        N_("Cluster health, nodes and disk"),
        "cluster: monitor",
        (("/_cluster/health", {}), ("/_nodes/stats/jvm", {"filter_path": "nodes.*.name"})),
    ),
    Capability(
        "indices",
        N_("Indices, mappings, settings and data streams"),
        "cluster: monitor; indices '*': monitor, view_index_metadata",
        (
            ("/_cat/indices", {"format": "json", "h": "index", "expand_wildcards": "all"}),
            ("/_cluster/state/metadata", {"filter_path": "metadata.indices.*.state"}),
            ("/*,.*/_mapping", {"filter_path": "*.mappings._meta"}),
        ),
    ),
    Capability(
        "templates",
        N_("Index and component templates"),
        "cluster: monitor",
        (("/_index_template", {"filter_path": "index_templates.name"}),),
    ),
    Capability(
        "ilm",
        N_("Lifecycle policies (ILM)"),
        "cluster: read_ilm",
        (("/_ilm/policy", {"filter_path": "*.version"}),),
    ),
    Capability(
        "snapshots",
        N_("Snapshot repositories and SLM policies"),
        "cluster: monitor_snapshot, read_slm",
        (("/_snapshot", {"filter_path": "*.type"}), ("/_slm/policy", {"filter_path": "*.version"})),
    ),
    Capability(
        "pipelines",
        N_("Ingest pipelines"),
        "cluster: read_pipeline",
        (("/_ingest/pipeline", {"filter_path": "*.description"}),),
    ),
    Capability(
        "security",
        N_("Users, roles and API keys"),
        "cluster: read_security",
        (("/_security/user", {"filter_path": "*.username"}),),
    ),
)


# Optional extras beyond the read-only role: (key, label, index privilege). Checked with _has_privileges,
# so nothing is run; see deploy/es-setup/esm_disk_usage-role.json.
OPTIONAL_PRIVILEGES: tuple[tuple[str, str, str, str], ...] = (
    (
        "disk_usage",
        N_("Disk usage per field (on demand)"),
        "indices:admin/analyze_disk_usage",
        "indices '*': indices:admin/analyze_disk_usage (role esm_disk_usage)",
    ),
    # Counting the documents of an index with nested fields needs read access, which the read-only role
    # does not have: without it, counts include the nested documents (and nothing is tried, so the
    # audit log stays free of refused requests).
    (
        "documents",
        N_("Exact document counts of indices with nested fields"),
        "read",
        "indices '*': read (not granted by esm_monitor: counts then include nested documents)",
    ),
)


async def _has_index_privilege(es: ESClient, privilege: str) -> tuple[bool, str | None]:
    try:
        data = await es.post(
            "/_security/user/_has_privileges", {"index": [{"names": ["*"], "privileges": [privilege]}]}
        )
    except ESError as exc:
        if security_off(exc):
            return True, None  # no security: everything is allowed
        return False, f"{exc.error_type}: {exc.reason}"[:300]
    granted = bool((data or {}).get("has_all_requested"))
    return granted, None if granted else N_("not granted")


SECURITY_OFF = N_("security is off on this cluster")


def _probes(cap: Capability, gates: Gates) -> tuple[tuple[str, dict[str, Any]], ...]:
    """The probes the cluster's version has: older ones read the same thing another way, or not at all."""
    out = []
    for path, params in cap.probes:
        if path == "/_index_template" and not gates.composable_templates:
            path, params = "/_template", {"filter_path": "*.order"}
        if path.startswith("/_cat/") and not gates.hidden_indices:
            params = {k: v for k, v in params.items() if k != "expand_wildcards"}
        out.append((path, params))
    return tuple(out)


async def probe_capabilities(es: ESClient, gates: Gates = RECENT) -> dict[str, dict[str, Any]]:
    """Try one cheap read per feature. 403 = not allowed; 404 = allowed, nothing configured yet."""
    result: dict[str, dict[str, Any]] = {}
    for cap in CAPABILITIES:
        ok, reason = True, None
        for path, params in _probes(cap, gates):
            try:
                await es.get(path, **params)
            except ESError as exc:
                if exc.status == 404:
                    continue
                ok = False
                reason = SECURITY_OFF if security_off(exc) else f"{exc.error_type}: {exc.reason}"[:300]
                break
        result[cap.key] = {"label": cap.label, "ok": ok, "needs": cap.privileges, "reason": reason}
    for key, label, privilege, needs in OPTIONAL_PRIVILEGES:
        ok, reason = await _has_index_privilege(es, privilege)
        result[key] = {"label": label, "ok": ok, "needs": needs, "reason": reason, "optional": True}
    return result


LABELS = {cap.key: cap.label for cap in CAPABILITIES} | {
    key: label for key, label, _, _ in OPTIONAL_PRIVILEGES
}


def capabilities_out(capabilities: dict[str, Any] | None) -> dict[str, Any]:
    """What an account may do, as stored by collection (English), in the reader's language."""
    out: dict[str, Any] = {}
    for key, cap in (capabilities or {}).items():
        if not isinstance(cap, dict):
            continue
        reason = cap.get("reason")
        out[key] = {
            **cap,
            "label": t(LABELS.get(key, cap.get("label") or key)),
            "reason": t(reason) if reason in ("not granted", SECURITY_OFF) else reason,
        }
    return out
