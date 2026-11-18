"""Plain sentences for audit events: "dev-bob deleted index app-legacy-2026.11.05"."""

import re
from typing import Any

# What an admin action did: "{on}" is where the indices or patterns go; without any, it is left out together
# with the word before it ("changed the mapping of {on}" -> "changed the mapping").
PHRASES = {
    "indices:admin/create": "created index {on}",
    "indices:admin/auto_create": "created {on} on first write",
    "indices:admin/delete": "deleted index {on}",
    "indices:admin/close": "closed index {on}",
    "indices:admin/open": "opened index {on}",
    "indices:admin/block/add": "blocked writes to {on}",
    "indices:admin/mapping/put": "changed the mapping of {on}",
    "indices:admin/mapping/auto_put": "added fields to {on} (dynamic mapping)",
    "indices:admin/settings/update": "changed the settings of {on}",
    "indices:admin/aliases": "changed the aliases of {on}",
    "indices:admin/rollover": "rolled over {on}",
    "indices:admin/forcemerge": "force-merged {on}",
    "indices:admin/shrink": "shrank {on}",
    "indices:admin/split": "split {on}",
    "indices:admin/clone": "cloned {on}",
    "indices:admin/resize": "resized {on}",
    "indices:admin/data_stream/create": "created data stream {on}",
    "indices:admin/data_stream/delete": "deleted data stream {on}",
    "indices:admin/data_stream/migrate": "turned alias {on} into a data stream",
    "indices:admin/data_stream/modify": "changed the backing indices of {on}",
    "indices:admin/index_template/put": "saved an index template for {on}",
    "indices:admin/index_template/delete": "deleted an index template",
    "indices:admin/template/put": "saved a legacy template for {on}",
    "indices:admin/template/delete": "deleted a legacy template",
    "cluster:admin/component_template/put": "saved a component template",
    "cluster:admin/component_template/delete": "deleted a component template",
    "cluster:admin/ilm/put": "saved a lifecycle policy",
    "cluster:admin/ilm/delete": "deleted a lifecycle policy",
    "cluster:admin/ilm/start": "started ILM",
    "cluster:admin/ilm/stop": "stopped ILM",
    "cluster:admin/ingest/pipeline/put": "saved an ingest pipeline",
    "cluster:admin/ingest/pipeline/delete": "deleted an ingest pipeline",
    "cluster:admin/settings/update": "changed cluster settings",
    "cluster:admin/repository/put": "saved a snapshot repository",
    "cluster:admin/repository/delete": "deleted a snapshot repository",
    "cluster:admin/snapshot/create": "took a snapshot of {on}",
    "cluster:admin/snapshot/delete": "deleted a snapshot",
    "cluster:admin/snapshot/restore": "restored a snapshot",
    "cluster:admin/slm/put": "saved a snapshot policy",
    "cluster:admin/slm/delete": "deleted a snapshot policy",
    "cluster:admin/slm/execute": "ran a snapshot policy",
    "cluster:admin/script/put": "saved a stored script",
    "cluster:admin/script/delete": "deleted a stored script",
    "cluster:admin/reroute": "moved shards (reroute)",
    "cluster:admin/xpack/security/user/put": "saved a user",
    "cluster:admin/xpack/security/user/delete": "deleted a user",
    "cluster:admin/xpack/security/user/change_password": "changed a password",
    "cluster:admin/xpack/security/user/set_enabled": "enabled or disabled a user",
    "cluster:admin/xpack/security/role/put": "saved a role",
    "cluster:admin/xpack/security/role/delete": "deleted a role",
    "cluster:admin/xpack/security/role_mapping/put": "saved a role mapping",
    "cluster:admin/xpack/security/role_mapping/delete": "deleted a role mapping",
    "cluster:admin/xpack/security/api_key/create": "created an API key",
    "cluster:admin/xpack/security/api_key/grant": "created an API key for someone",
    "cluster:admin/xpack/security/api_key/update": "changed an API key",
    "cluster:admin/xpack/security/api_key/invalidate": "invalidated API keys",
}
ARTICLE = re.compile(r"\b(?:a|an) ")
WITHOUT_TARGETS = re.compile(r"\s+(?:of|to|for|on)?\s*\{on\}")

# Refused requests: "dev-alice was refused <phrase> on catalog-products".
REFUSED = {
    "indices:data/read/": "a search or read on {on}",
    "indices:data/write/": "a write to {on}",
    "cluster:monitor/": "a monitoring call",
    "indices:monitor/": "a monitoring call on {on}",
}
OBJECTS = {
    "user": "user",
    "role": "role",
    "role_mapping": "role mapping",
    "apikey": "API key",
    "apikeys": "API keys",
    "service_token": "service token",
    "privileges": "application privileges",
}
VERBS = {
    "put": "saved",
    "delete": "deleted",
    "create": "created",
    "invalidate": "invalidated",
    "change": "changed",
}
# REST paths that name the object an admin action changed: PUT /_index_template/<name>
NAMED_PATHS = re.compile(
    r"^/_(?:index_template|component_template|template|ilm/policy|ingest/pipeline|slm/policy|snapshot|"
    r"security/role|security/role_mapping|security/user|scripts)/(?P<name>[^/?]+)"
)
MAX_TARGETS = 3


def targets_text(names: list[str]) -> str:
    if not names:
        return ""
    shown = ", ".join(names[:MAX_TARGETS])
    return f"{shown} and {len(names) - MAX_TARGETS} more" if len(names) > MAX_TARGETS else shown


def change_parts(change: dict[str, Any]) -> tuple[str, str, str | None]:
    """{"put": {"role": {"name": "x", ...}}} -> ("put", "role", "x")."""
    for op, objects in change.items():
        if not isinstance(objects, dict):
            continue
        for kind, body in objects.items():
            if not isinstance(body, dict):
                continue
            if op == "change" and kind in ("password", "disable", "enable"):
                # change.password.user.name, change.disable.user.name
                return kind, "user", (body.get("user") or {}).get("name")
            name = body.get("name") or body.get("id")
            if not name and isinstance(body.get("ids"), list):
                name = ", ".join(str(i) for i in body["ids"][:MAX_TARGETS])
            return op, kind, str(name) if name else None
    return "change", "security setting", None


def change_text(change: dict[str, Any]) -> str:
    """A security change without its author: "saved role shipping-writer"."""
    return describe_change("", change).strip()


def describe_change(actor: str, change: dict[str, Any]) -> str:
    op, kind, name = change_parts(change)
    if op == "password":
        return f"{actor} changed the password of {name or 'a user'}"
    if op in ("enable", "disable"):
        return f"{actor} {op}d user {name or '?'}"
    noun = OBJECTS.get(kind, kind.replace("_", " "))
    verb = VERBS.get(op, op)
    return f"{actor} {verb} {noun} {name}" if name else f"{actor} {verb} {noun}"


def object_name(url_path: str | None) -> str | None:
    match = NAMED_PATHS.match(url_path or "")
    return match["name"] if match else None


def fill(phrase: str, on: str) -> str:
    """Put the targets in a phrase, or leave them out with the word before them."""
    if "{on}" not in phrase:
        return f"{phrase} {on}" if on else phrase
    return phrase.replace("{on}", on) if on else WITHOUT_TARGETS.sub("", phrase)


def describe(
    *,
    actor: str,
    kind: str,
    action: str | None,
    event_action: str,
    targets: list[str],
    change: dict[str, Any] | None = None,
    url_path: str | None = None,
    origin_ip: str | None = None,
    automatic: bool = False,
    run_by: str | None = None,
) -> str:
    where = f" from {origin_ip}" if origin_ip else ""
    on = targets_text(targets)
    if kind == "failed":
        if event_action == "tampered_request":
            return f"A tampered request{where}"
        return f"Failed sign-in as {actor}{where}"
    if kind == "run_as":
        granted = event_action == "run_as_granted"
        return f"{run_by or '?'} {'acted as' if granted else 'was refused acting as'} {actor} (run as)"
    if event_action == "connection_denied":
        return f"Connection{where} refused by the IP filter"
    if event_action == "anonymous_access_denied":
        return f"An anonymous request{where} was refused"
    if kind == "security" and change:
        return describe_change(actor, change)
    if kind == "denied":
        phrase = next((p for prefix, p in REFUSED.items() if (action or "").startswith(prefix)), None)
        return f"{actor} was refused " + fill(phrase or f"{action} on {{on}}", on)
    phrase = PHRASES.get(action or "", f"ran {action} on {{on}}")
    name = None if on else object_name(url_path)
    # PUT /_index_template/web: "saved index template web" (the name, not the article).
    done = ARTICLE.sub("", fill(phrase, ""), count=1) + f" {name}" if name else fill(phrase, on)
    return f"Elasticsearch {done} as {actor} (automatic)" if automatic else f"{actor} {done}"
