"""Plain sentences for audit events: "dev-bob deleted index app-legacy-2026.11.05".

Each sentence is a message (esm.i18n), in the reader's language. The events kept in the telemetry store hold
the fields a sentence is made of, so `describe_doc` writes it again for each reader: events read before a
translation existed show in that language too.
"""

import re
from typing import Any

from esm.i18n import N_, Msg, T, Text, items

# What an admin action did: with its targets ({on}), without them, and with the object's name from the REST
# path (PUT /_index_template/web: "saved index template web").
PHRASES: dict[str, tuple[str, str, str | None]] = {
    "indices:admin/create": (N_("created index {on}"), N_("created index"), None),
    "indices:admin/auto_create": (N_("created {on} on first write"), N_("created on first write"), None),
    "indices:admin/delete": (N_("deleted index {on}"), N_("deleted index"), None),
    "indices:admin/close": (N_("closed index {on}"), N_("closed index"), None),
    "indices:admin/open": (N_("opened index {on}"), N_("opened index"), None),
    "indices:admin/block/add": (N_("blocked writes to {on}"), N_("blocked writes"), None),
    "indices:admin/mapping/put": (N_("changed the mapping of {on}"), N_("changed the mapping"), None),
    "indices:admin/mapping/auto_put": (
        N_("added fields to {on} (dynamic mapping)"),
        N_("added fields (dynamic mapping)"),
        None,
    ),
    "indices:admin/settings/update": (N_("changed the settings of {on}"), N_("changed the settings"), None),
    "indices:admin/aliases": (N_("changed the aliases of {on}"), N_("changed the aliases"), None),
    "indices:admin/rollover": (N_("rolled over {on}"), N_("rolled over"), None),
    "indices:admin/forcemerge": (N_("force-merged {on}"), N_("force-merged"), None),
    "indices:admin/shrink": (N_("shrank {on}"), N_("shrank"), None),
    "indices:admin/split": (N_("split {on}"), N_("split"), None),
    "indices:admin/clone": (N_("cloned {on}"), N_("cloned"), None),
    "indices:admin/resize": (N_("resized {on}"), N_("resized"), None),
    "indices:admin/data_stream/create": (N_("created data stream {on}"), N_("created data stream"), None),
    "indices:admin/data_stream/delete": (N_("deleted data stream {on}"), N_("deleted data stream"), None),
    "indices:admin/data_stream/migrate": (
        N_("turned alias {on} into a data stream"),
        N_("turned alias into a data stream"),
        None,
    ),
    "indices:admin/data_stream/modify": (
        N_("changed the backing indices of {on}"),
        N_("changed the backing indices"),
        None,
    ),
    "indices:admin/index_template/put": (
        N_("saved an index template for {on}"),
        N_("saved an index template"),
        N_("saved index template {name}"),
    ),
    "indices:admin/index_template/delete": (
        N_("deleted an index template {on}"),
        N_("deleted an index template"),
        N_("deleted index template {name}"),
    ),
    "indices:admin/template/put": (
        N_("saved a legacy template for {on}"),
        N_("saved a legacy template"),
        N_("saved legacy template {name}"),
    ),
    "indices:admin/template/delete": (
        N_("deleted a legacy template {on}"),
        N_("deleted a legacy template"),
        N_("deleted legacy template {name}"),
    ),
    "cluster:admin/component_template/put": (
        N_("saved a component template {on}"),
        N_("saved a component template"),
        N_("saved component template {name}"),
    ),
    "cluster:admin/component_template/delete": (
        N_("deleted a component template {on}"),
        N_("deleted a component template"),
        N_("deleted component template {name}"),
    ),
    "cluster:admin/ilm/put": (
        N_("saved a lifecycle policy {on}"),
        N_("saved a lifecycle policy"),
        N_("saved lifecycle policy {name}"),
    ),
    "cluster:admin/ilm/delete": (
        N_("deleted a lifecycle policy {on}"),
        N_("deleted a lifecycle policy"),
        N_("deleted lifecycle policy {name}"),
    ),
    "cluster:admin/ilm/start": (N_("started ILM {on}"), N_("started ILM"), None),
    "cluster:admin/ilm/stop": (N_("stopped ILM {on}"), N_("stopped ILM"), None),
    "cluster:admin/ingest/pipeline/put": (
        N_("saved an ingest pipeline {on}"),
        N_("saved an ingest pipeline"),
        N_("saved ingest pipeline {name}"),
    ),
    "cluster:admin/ingest/pipeline/delete": (
        N_("deleted an ingest pipeline {on}"),
        N_("deleted an ingest pipeline"),
        N_("deleted ingest pipeline {name}"),
    ),
    "cluster:admin/settings/update": (
        N_("changed cluster settings {on}"),
        N_("changed cluster settings"),
        None,
    ),
    "cluster:admin/repository/put": (
        N_("saved a snapshot repository {on}"),
        N_("saved a snapshot repository"),
        N_("saved snapshot repository {name}"),
    ),
    "cluster:admin/repository/delete": (
        N_("deleted a snapshot repository {on}"),
        N_("deleted a snapshot repository"),
        N_("deleted snapshot repository {name}"),
    ),
    "cluster:admin/snapshot/create": (
        N_("took a snapshot of {on}"),
        N_("took a snapshot"),
        N_("took snapshot {name}"),
    ),
    "cluster:admin/snapshot/delete": (
        N_("deleted a snapshot {on}"),
        N_("deleted a snapshot"),
        N_("deleted snapshot {name}"),
    ),
    "cluster:admin/snapshot/restore": (
        N_("restored a snapshot {on}"),
        N_("restored a snapshot"),
        N_("restored snapshot {name}"),
    ),
    "cluster:admin/slm/put": (
        N_("saved a snapshot policy {on}"),
        N_("saved a snapshot policy"),
        N_("saved snapshot policy {name}"),
    ),
    "cluster:admin/slm/delete": (
        N_("deleted a snapshot policy {on}"),
        N_("deleted a snapshot policy"),
        N_("deleted snapshot policy {name}"),
    ),
    "cluster:admin/slm/execute": (
        N_("ran a snapshot policy {on}"),
        N_("ran a snapshot policy"),
        N_("ran snapshot policy {name}"),
    ),
    "cluster:admin/script/put": (
        N_("saved a stored script {on}"),
        N_("saved a stored script"),
        N_("saved stored script {name}"),
    ),
    "cluster:admin/script/delete": (
        N_("deleted a stored script {on}"),
        N_("deleted a stored script"),
        N_("deleted stored script {name}"),
    ),
    "cluster:admin/reroute": (N_("moved shards (reroute) {on}"), N_("moved shards (reroute)"), None),
    "cluster:admin/xpack/security/user/put": (
        N_("saved a user {on}"),
        N_("saved a user"),
        N_("saved user {name}"),
    ),
    "cluster:admin/xpack/security/user/delete": (
        N_("deleted a user {on}"),
        N_("deleted a user"),
        N_("deleted user {name}"),
    ),
    "cluster:admin/xpack/security/user/change_password": (
        N_("changed a password {on}"),
        N_("changed a password"),
        None,
    ),
    "cluster:admin/xpack/security/user/set_enabled": (
        N_("enabled or disabled a user {on}"),
        N_("enabled or disabled a user"),
        None,
    ),
    "cluster:admin/xpack/security/role/put": (
        N_("saved a role {on}"),
        N_("saved a role"),
        N_("saved role {name}"),
    ),
    "cluster:admin/xpack/security/role/delete": (
        N_("deleted a role {on}"),
        N_("deleted a role"),
        N_("deleted role {name}"),
    ),
    "cluster:admin/xpack/security/role_mapping/put": (
        N_("saved a role mapping {on}"),
        N_("saved a role mapping"),
        N_("saved role mapping {name}"),
    ),
    "cluster:admin/xpack/security/role_mapping/delete": (
        N_("deleted a role mapping {on}"),
        N_("deleted a role mapping"),
        N_("deleted role mapping {name}"),
    ),
    "cluster:admin/xpack/security/api_key/create": (
        N_("created an API key {on}"),
        N_("created an API key"),
        None,
    ),
    "cluster:admin/xpack/security/api_key/grant": (
        N_("created an API key for someone {on}"),
        N_("created an API key for someone"),
        None,
    ),
    "cluster:admin/xpack/security/api_key/update": (
        N_("changed an API key {on}"),
        N_("changed an API key"),
        None,
    ),
    "cluster:admin/xpack/security/api_key/invalidate": (
        N_("invalidated API keys {on}"),
        N_("invalidated API keys"),
        None,
    ),
}

# Refused requests: "dev-alice was refused a search or read on catalog-products".
REFUSED: dict[str, tuple[str, str]] = {
    "indices:data/read/": (N_("a search or read on {on}"), N_("a search or read")),
    "indices:data/write/": (N_("a write to {on}"), N_("a write")),
    "cluster:monitor/": (N_("a monitoring call {on}"), N_("a monitoring call")),
    "indices:monitor/": (N_("a monitoring call on {on}"), N_("a monitoring call")),
}
OBJECTS = {
    "user": N_("user"),
    "role": N_("role"),
    "role_mapping": N_("role mapping"),
    "apikey": N_("API key"),
    "apikeys": N_("API keys"),
    "service_token": N_("service token"),
    "privileges": N_("application privileges"),
}
VERBS = {
    "put": N_("saved"),
    "delete": N_("deleted"),
    "create": N_("created"),
    "invalidate": N_("invalidated"),
    "change": N_("changed"),
}
# REST paths that name the object an admin action changed: PUT /_index_template/<name>
NAMED_PATHS = re.compile(
    r"^/_(?:index_template|component_template|template|ilm/policy|ingest/pipeline|slm/policy|snapshot|"
    r"security/role|security/role_mapping|security/user|scripts)/(?P<name>[^/?]+)"
)
MAX_TARGETS = 3


def targets_text(names: list[str]) -> Msg | str:
    """ "a, b, c and 2 more"."""
    return items(names, MAX_TARGETS)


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


def _security_change(actor: str | None, op: str, kind: str, name: str | None) -> Msg:
    """A security change, with its author or (actor None) without: "saved role shipping-writer"."""
    if op == "password":
        if actor is None:
            return (
                T("changed the password of {name}", name=name)
                if name
                else T("changed the password of a user")
            )
        if name:
            return T("{actor} changed the password of {name}", actor=actor, name=name)
        return T("{actor} changed the password of a user", actor=actor)
    if op in ("enable", "disable"):
        done = (
            T("enabled user {name}", name=name or "?")
            if op == "enable"
            else T("disabled user {name}", name=name or "?")
        )
        return done if actor is None else T("{actor} {done}", actor=actor, done=done)
    noun = OBJECTS.get(kind)
    what: Text = T(noun) if noun else kind.replace("_", " ")
    verb: Text = T(VERBS[op]) if op in VERBS else op
    if actor is None:
        return (
            T("{verb} {object} {name}", verb=verb, object=what, name=name)
            if name
            else T("{verb} {object}", verb=verb, object=what)
        )
    if name:
        return T("{actor} {verb} {object} {name}", actor=actor, verb=verb, object=what, name=name)
    return T("{actor} {verb} {object}", actor=actor, verb=verb, object=what)


def describe_change(actor: str, change: dict[str, Any]) -> str:
    return _security_change(actor, *change_parts(change)).render()


def change_text(change: dict[str, Any]) -> str:
    """A security change without its author: "saved role shipping-writer"."""
    return _security_change(None, *change_parts(change)).render()


def object_name(url_path: str | None) -> str | None:
    match = NAMED_PATHS.match(url_path or "")
    return match["name"] if match else None


def describe_msg(
    *,
    actor: str,
    kind: str,
    action: str | None,
    event_action: str,
    targets: list[str],
    change: tuple[str, str, str | None] | None = None,
    url_path: str | None = None,
    origin_ip: str | None = None,
    automatic: bool = False,
    run_by: str | None = None,
) -> Msg:
    """The sentence for one kept event; `change` is (op, object, name) of a security change."""
    on = targets_text(targets)
    if kind == "failed":
        if event_action == "tampered_request":
            return T("A tampered request from {ip}", ip=origin_ip) if origin_ip else T("A tampered request")
        if origin_ip:
            return T("Failed sign-in as {actor} from {ip}", actor=actor, ip=origin_ip)
        return T("Failed sign-in as {actor}", actor=actor)
    if kind == "run_as":
        if event_action == "run_as_granted":
            return T("{runner} acted as {actor} (run as)", runner=run_by or "?", actor=actor)
        return T("{runner} was refused acting as {actor} (run as)", runner=run_by or "?", actor=actor)
    if event_action == "connection_denied":
        if origin_ip:
            return T("Connection from {ip} refused by the IP filter", ip=origin_ip)
        return T("Connection refused by the IP filter")
    if event_action == "anonymous_access_denied":
        if origin_ip:
            return T("An anonymous request from {ip} was refused", ip=origin_ip)
        return T("An anonymous request was refused")
    if kind == "security" and change:
        return _security_change(actor, *change)
    if kind == "denied":
        refused = next((p for prefix, p in REFUSED.items() if (action or "").startswith(prefix)), None)
        what: Text
        if refused:
            what = T(refused[0], on=on) if on else T(refused[1])
        else:
            what = T("{action} on {on}", action=action, on=on) if on else (action or "?")
        return T("{actor} was refused {what}", actor=actor, what=what)
    with_targets, without, named = PHRASES.get(
        action or "", (N_("ran {action} on {on}"), N_("ran {action}"), None)
    )
    name = None if on else object_name(url_path)
    if on:
        done = T(with_targets, on=on, action=action)
    elif name:
        done = T(named, name=name) if named else T("{done} {name}", done=T(without, action=action), name=name)
    else:
        done = T(without, action=action)
    if automatic:
        return T("Elasticsearch {done} as {actor} (automatic)", done=done, actor=actor)
    return T("{actor} {done}", actor=actor, done=done)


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
    return describe_msg(
        actor=actor,
        kind=kind,
        action=action,
        event_action=event_action,
        targets=targets,
        change=change_parts(change) if change else None,
        url_path=url_path,
        origin_ip=origin_ip,
        automatic=automatic,
        run_by=run_by,
    ).render()


def describe_doc(doc: dict[str, Any]) -> Msg:
    """The sentence of an event as the telemetry store keeps it (see esm.audit.aggregate)."""
    change = doc.get("change") or None
    return describe_msg(
        actor=str((doc.get("principal") or {}).get("name") or "someone"),
        kind=str(doc.get("kind") or ""),
        action=doc.get("action"),
        event_action=str(doc.get("event_action") or ""),
        targets=list(doc.get("indices") or []),
        change=(str(change.get("op")), str(change.get("object")), change.get("name")) if change else None,
        url_path=(doc.get("url") or {}).get("path"),
        origin_ip=(doc.get("origin") or {}).get("ip"),
        automatic=bool(doc.get("automatic")),
        run_by=doc.get("run_by"),
    )
