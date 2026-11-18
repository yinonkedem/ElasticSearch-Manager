"""Elasticsearch security audit events: reading them in either shape, and what each one means.

Two shapes reach an audit data stream:
- raw: each line of <cluster>_audit.json as Elasticsearch wrote it (Filebeat without the module, Logstash):
  dotted names such as "event.action", "user.name", "action", "indices".
- ecs: Filebeat's elasticsearch module or the Elastic Agent integration: ECS fields (event.action,
  user.name, source.ip) plus elasticsearch.audit.*. The module also keeps the original line in `message`.

Both become an AuditEvent. When the original line is there it is read instead of the ECS fields, because
the module renames some attributes (for put_user, `user.name` becomes the user that was changed).
"""

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

RAW, ECS = "raw", "ecs"
PROFILES = (RAW, ECS)
# Where each shape keeps the time a document reached the stream: the tail reads in this order, so events
# that arrive late (a shipper catching up) are still read once.
TAIL_FIELD = {RAW: "@timestamp", ECS: "event.ingested"}

SUCCESS, DENIED, FAILED = "success", "denied", "failed"
OUTCOMES = {
    "access_granted": SUCCESS,
    "authentication_success": SUCCESS,
    "run_as_granted": SUCCESS,
    "connection_granted": SUCCESS,
    "access_denied": DENIED,
    "anonymous_access_denied": DENIED,
    "run_as_denied": DENIED,
    "connection_denied": DENIED,
    "authentication_failed": FAILED,
    "realm_authentication_failed": FAILED,
    "tampered_request": FAILED,
}
SECURITY_CHANGE = "security_config_change"

READ, WRITE, ADMIN, SECURITY, MONITOR, AUTH, OTHER = (
    "read",
    "write",
    "admin",
    "security",
    "monitor",
    "auth",
    "other",
)
CATEGORIES = (READ, WRITE, ADMIN, SECURITY, MONITOR, AUTH, OTHER)
# Path segments of actions that only look: indices:admin/mappings/get, cluster:admin/ilm/explain...
READ_ONLY_VERBS = frozenset(
    {
        "analyze",
        "authenticate",
        "check",
        "exists",
        "explain",
        "field_caps",
        "get",
        "get_builtin_privileges",
        "get_privileges",
        "has_privileges",
        "info",
        "list",
        "list_privileges",
        "query",
        "resolve",
        "simulate",
        "simulate_index",
        "simulate_template",
        "stats",
        "status",
        "suggest",
        "validate",
        "verify",
    }
)
# Security actions that are part of signing in, not changes to users, roles or keys.
SIGN_IN = ("security/token/", "security/saml/", "security/oidc/", "security/profile/activate")
SUFFIX = re.compile(r"(\[[^\]]*\])+$")  # bulk[s][p], search[phase/query], stats[n]
OP_TYPE = re.compile(r":op_type/\w+$")  # indices:data/write/index:op_type/create


@dataclass(slots=True)
class AuditEvent:
    doc_id: str  # where it is stored: "<index>/<_id>"
    ts: datetime
    layer: str  # rest | transport | ip_filter | security_config_change
    event_action: str  # access_granted, authentication_failed, put_role...
    cluster_uuid: str | None = None
    cluster_name: str | None = None
    node_id: str | None = None
    action: str | None = None  # indices:admin/delete...
    request_name: str | None = None
    request_id: str | None = None
    indices: tuple[str, ...] = ()
    user: str | None = None
    realm: str | None = None
    roles: tuple[str, ...] = ()
    run_by: str | None = None  # who signed in, when `user` is the user they act as (run_as)
    auth_type: str | None = None  # REALM | API_KEY | TOKEN | ANONYMOUS
    api_key_id: str | None = None
    api_key_name: str | None = None
    origin_type: str | None = None  # rest | transport | local_node
    origin_ip: str | None = None
    url_path: str | None = None
    method: str | None = None
    opaque_id: str | None = None
    trace_id: str | None = None
    change: dict[str, Any] = field(default_factory=dict)  # security_config_change: {"put": {"role": ...}}

    @property
    def outcome(self) -> str | None:
        if self.layer == SECURITY_CHANGE:
            return SUCCESS
        return OUTCOMES.get(self.event_action)

    @property
    def automatic(self) -> bool:
        """Run by Elasticsearch itself (lifecycle, snapshots, shard requests) with a user's permissions."""
        return self.origin_type == "local_node"


def flatten(doc: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """{"user": {"name": "x"}, "event.action": "y"} -> {"user.name": "x", "event.action": "y"}.

    Stored _source keeps the shipper's dotted names; synthetic _source (logsdb) nests them. Lists stay values.
    """
    flat: dict[str, Any] = {}
    for key, value in doc.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            flat.update(flatten(value, f"{name}."))
        else:
            flat[name] = value
    return flat


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace(",", "."))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _text(value: Any) -> str | None:
    if isinstance(value, list):
        value = value[0] if value else None
    return str(value) if value not in (None, "") else None


def _names(value: Any) -> tuple[str, ...]:
    if value in (None, ""):
        return ()
    if isinstance(value, str):
        return (value,)
    return tuple(str(v) for v in value if v not in (None, ""))


def origin_ip(address: str | None) -> str | None:
    """ "[::1]:54894" -> "::1", "172.19.0.1:58906" -> "172.19.0.1"."""
    if not address:
        return None
    if address.startswith("["):
        return address[1 : address.find("]")] if "]" in address else address
    host, _, port = address.rpartition(":")
    return host if host and port.isdigit() and host.count(":") == 0 else address


def detect(flat: dict[str, Any]) -> str:
    """Which shape a (flattened) document has."""
    return ECS if any(k.startswith("elasticsearch.audit.") for k in flat) else RAW


def _change(flat: dict[str, Any]) -> dict[str, Any]:
    """The details of a security change ({"put": {"role": {...}}}), as nested objects again."""
    change: dict[str, Any] = {}
    for key, value in flat.items():
        head = key.split(".", 1)[0]
        if head not in ("put", "delete", "create", "change", "invalidate") or "." not in key:
            continue
        node = change
        *parents, leaf = key.split(".")
        for part in parents:
            node = node.setdefault(part, {})
        node[leaf] = value
    return change


def from_raw(doc_id: str, flat: dict[str, Any], fallback_ts: datetime | None = None) -> AuditEvent | None:
    if flat.get("type") not in (None, "audit"):
        return None
    layer = _text(flat.get("event.type"))
    event_action = _text(flat.get("event.action"))
    ts = parse_time(flat.get("timestamp")) or parse_time(flat.get("@timestamp")) or fallback_ts
    if not layer or not event_action or ts is None:
        return None
    return AuditEvent(
        doc_id=doc_id,
        ts=ts,
        layer=layer,
        event_action=event_action,
        cluster_uuid=_text(flat.get("cluster.uuid")),
        cluster_name=_text(flat.get("cluster.name")),
        node_id=_text(flat.get("node.id")),
        action=_text(flat.get("action")),
        request_name=_text(flat.get("request.name")),
        request_id=_text(flat.get("request.id")),
        indices=_names(flat.get("indices")),
        user=_text(flat.get("user.name")),
        realm=_text(flat.get("user.realm")) or _text(flat.get("realm")),
        roles=_names(flat.get("user.roles")),
        run_by=_text(flat.get("user.run_by.name")),
        auth_type=_text(flat.get("authentication.type")),
        api_key_id=_text(flat.get("apikey.id")),
        api_key_name=_text(flat.get("apikey.name")),
        origin_type=_text(flat.get("origin.type")),
        origin_ip=origin_ip(_text(flat.get("origin.address"))),
        url_path=_text(flat.get("url.path")),
        method=_text(flat.get("request.method")),
        opaque_id=_text(flat.get("opaque_id")),
        trace_id=_text(flat.get("trace.id")),
        change=_change(flat) if layer == SECURITY_CHANGE else {},
    )


def from_ecs(doc_id: str, flat: dict[str, Any]) -> AuditEvent | None:
    ts = parse_time(flat.get("@timestamp"))
    message = flat.get("message")
    if isinstance(message, str) and message.startswith("{"):
        try:
            original = json.loads(message)
        except ValueError:
            original = None
        if isinstance(original, dict):
            return from_raw(doc_id, flatten(original), ts)
    a = "elasticsearch.audit."
    audit = {k[len(a) :]: v for k, v in flat.items() if k.startswith(a)}
    layer = _text(audit.get("layer"))
    event_action = _text(flat.get("event.action"))
    if not layer or not event_action or ts is None:
        return None
    security_change = layer == SECURITY_CHANGE
    return AuditEvent(
        doc_id=doc_id,
        ts=ts,
        layer=layer,
        event_action=event_action,
        cluster_uuid=_text(flat.get("elasticsearch.cluster.uuid")),
        cluster_name=_text(flat.get("elasticsearch.cluster.name")),
        node_id=_text(flat.get("elasticsearch.node.id")),
        action=_text(flat.get(f"{a}action")),
        request_name=_text(flat.get(f"{a}request.name")),
        request_id=_text(flat.get(f"{a}request.id")) or _text(flat.get("http.request.id")),
        indices=_names(flat.get(f"{a}indices")),
        # In security changes the module puts the changed user in user.name: never take it for the author.
        user=None if security_change else _text(flat.get("user.name")),
        realm=_text(flat.get(f"{a}user.realm")),
        roles=_names(flat.get(f"{a}user.roles")),
        run_by=_text(flat.get(f"{a}user.run_by.name")),
        auth_type=_text(flat.get(f"{a}authentication.type")),
        api_key_id=_text(flat.get(f"{a}apikey.id")),
        api_key_name=_text(flat.get(f"{a}apikey.name")),
        origin_type=_text(flat.get(f"{a}origin.type")),
        origin_ip=_text(flat.get("source.ip")) or origin_ip(_text(flat.get("source.address"))),
        url_path=_text(flat.get("url.path")) or _text(flat.get("url.original")),
        method=_text(flat.get("http.request.method")),
        opaque_id=_text(flat.get(f"{a}opaque_id")),
        trace_id=_text(flat.get("trace.id")),
        change=_change(audit) if security_change else {},
    )


def parse(hit: dict[str, Any], profile: str) -> AuditEvent | None:
    """One search hit -> AuditEvent, or None for anything that is not an audit event."""
    flat = flatten(hit.get("_source") or {})
    doc_id = f"{hit.get('_index', '')}/{hit.get('_id', '')}"
    if profile == ECS or (profile not in PROFILES and detect(flat) == ECS):
        return from_ecs(doc_id, flat)
    return from_raw(doc_id, flat)


# ---------------------------------------------------------------- what an action means
def normalize_action(action: str | None) -> str | None:
    """indices:data/write/bulk[s][p] -> indices:data/write/bulk; ...index:op_type/create -> ...index."""
    if not action:
        return action
    return OP_TYPE.sub("", SUFFIX.sub("", action))


def is_sub_request(event: AuditEvent) -> bool:
    """Shard, node and bulk-item requests that are part of a bigger one."""
    return bool(event.action and (event.action.endswith("]") or event.request_name == "BulkItemRequest"))


def read_only(action: str) -> bool:
    _, _, path = action.partition(":")
    return any(part in READ_ONLY_VERBS for part in path.split("/")[1:])


def category(action: str | None, event_action: str, layer: str) -> str:
    if layer == SECURITY_CHANGE:
        return SECURITY
    if layer in ("rest", "ip_filter") or event_action.startswith(("authentication_", "run_as_")):
        return AUTH
    if event_action in ("anonymous_access_denied", "tampered_request", "realm_authentication_failed"):
        return AUTH
    if not action:
        return OTHER
    if action.startswith("indices:data/read/"):
        return READ
    if action.startswith("indices:data/write/"):
        return WRITE
    if action.startswith(("cluster:monitor/", "indices:monitor/")):
        return MONITOR
    if action.startswith(("indices:admin/", "cluster:admin/")):
        if "security/" in action and any(part in action for part in SIGN_IN):
            return AUTH
        if read_only(action):
            return MONITOR
        return SECURITY if action.startswith("cluster:admin/xpack/security/") else ADMIN
    return OTHER


@dataclass(frozen=True, slots=True)
class Principal:
    key: str  # user:<name>, apikey:<id>, anonymous
    type: str  # user | api_key | service | anonymous
    name: str
    realm: str | None = None
    owner: str | None = None  # an API key's owner


ANONYMOUS = Principal("anonymous", "anonymous", "anonymous")
# A security change whose author's event has not been found (yet).
UNKNOWN = Principal("unknown", "unknown", "someone")


def principal(event: AuditEvent) -> Principal | None:
    """Who is behind an event: the API key when one was used, else the user. None when it does not say."""
    if event.auth_type == "API_KEY" and event.api_key_id:
        return Principal(
            f"apikey:{event.api_key_id}",
            "api_key",
            event.api_key_name or event.api_key_id,
            event.realm,
            event.user,
        )
    if event.event_action == "anonymous_access_denied" or event.auth_type == "ANONYMOUS":
        return ANONYMOUS
    if event.user:
        kind = "service" if event.auth_type == "TOKEN" and "/" in event.user else "user"
        return Principal(f"user:{event.user}", kind, event.user, event.realm)
    return None
