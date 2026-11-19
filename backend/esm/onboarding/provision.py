"""Running a plan against a cluster: the dry run and verification (with the portal's read-only account),
and the apply (with an elevated account entered for that one apply, never stored)."""

import base64
from datetime import UTC, datetime
from typing import Any

from esm.es.client import ESClient, ESError
from esm.i18n import N_, Msg, T, to_json
from esm.onboarding.plan import (
    CLUSTER_PRIVILEGE,
    Step,
    changed_paths,
    covers_role,
    digest,
    merge_role,
    merge_role_mapping,
    owner,
    simple_match,
)

TEMPLATE_KINDS = frozenset({"lifecycle", "pipeline", "component_template", "index_template"})


async def _get(es: ESClient, path: str, **params: Any) -> Any:
    try:
        return await es.get(path, **params)
    except ESError as exc:
        if exc.status == 404:
            return None
        raise


def _expired(key: dict[str, Any]) -> bool:
    expiration = key.get("expiration")
    return isinstance(expiration, int | float) and expiration < datetime.now(UTC).timestamp() * 1000


async def current(es: ESClient, step: Step) -> Any:
    """The object of this step as it is on the cluster, or None."""
    if step.kind == "lifecycle":
        data = await _get(es, f"/_ilm/policy/{step.name}")
        return ((data or {}).get(step.name) or {}).get("policy")
    if step.kind == "pipeline":
        return ((await _get(es, f"/_ingest/pipeline/{step.name}")) or {}).get(step.name)
    if step.kind == "component_template":
        items = ((await _get(es, f"/_component_template/{step.name}")) or {}).get("component_templates") or []
        return items[0]["component_template"] if items else None
    if step.kind == "index_template":
        items = ((await _get(es, f"/_index_template/{step.name}")) or {}).get("index_templates") or []
        return items[0]["index_template"] if items else None
    if step.kind == "data_stream":
        items = ((await _get(es, f"/_data_stream/{step.name}")) or {}).get("data_streams") or []
        return items[0] if items else None
    if step.kind == "index":
        return ((await _get(es, f"/{step.name}/_alias")) or {}).get(step.name)
    if step.kind == "role":
        return ((await _get(es, f"/_security/role/{step.name}")) or {}).get(step.name)
    if step.kind == "role_mapping":
        return ((await _get(es, f"/_security/role_mapping/{step.name}")) or {}).get(step.name)
    if step.kind == "api_key":
        keys = ((await _get(es, "/_security/api_key", name=step.name)) or {}).get("api_keys") or []
        return [k for k in keys if not k.get("invalidated") and not _expired(k)] or None
    raise ValueError(f"unknown step kind {step.kind}")


async def _resolve(es: ESClient, name: str) -> dict[str, list[dict[str, Any]]]:
    data = await _get(es, f"/_resolve/index/{name}", expand_wildcards="all")
    return data or {}


KIND_WORDS = {
    "component_template": N_("component template"),
    "index_template": N_("index template"),
    "ilm_policy": N_("lifecycle policy"),
    "ingest_pipeline": N_("ingest pipeline"),
    "role": N_("role"),
    "role_mapping": N_("role mapping"),
}
ACTION_WORDS = (N_("create"), N_("update"), N_("unchanged"), N_("exists"), N_("conflict"))


def _check(action: str, reason: Msg | None = None, **extra: Any) -> dict[str, Any]:
    """One step's dry run; the reason is kept as a message, shown in each reader's language."""
    return {"action": action, "reason": to_json(reason), **extra}


def compare(step: Step, now: Any, project: str, number: str, template: str | None = None) -> dict[str, Any]:
    """create, update, unchanged, exists or conflict, for one step and the object on the cluster.
    `template`: for a data stream, the index template the plan makes for it."""
    if now is None:
        return _check("create")
    if step.kind == "api_key":
        mine = [k for k in now if (k.get("metadata") or {}).get("request_id") == number]
        if mine:
            return _check(
                "exists", T("An active key from this request exists (id {id}).", id=mine[0].get("id"))
            )
        return _check(
            "create",
            T("{count} other active key(s) have this name; a new one is created.", count=len(now)),
        )
    if step.kind == "data_stream":
        used = now.get("template")
        if template and used != template:
            return _check(
                "exists",
                T(
                    "The data stream exists, created from the template {template}: the new template applies "
                    "from its next rollover (POST {name}/_rollover).",
                    template=used,
                    name=step.name,
                ),
                warning=True,
            )
        return _check("exists")
    if step.kind == "index":
        alias = next(iter((step.body or {}).get("aliases") or {}), None)
        if alias and alias not in (now.get("aliases") or {}):
            return _check(
                "conflict",
                T("The index {index} exists without the alias {alias}.", index=step.name, alias=alias),
            )
        return _check("exists")

    managed_by, of_project = owner(step.kind, now)
    if managed_by != "esm" or of_project != project:
        whose = (
            T(
                "project {project}",
                project=of_project,
            )
            if managed_by == "esm"
            else T("someone else (not ES Manager)")
        )
        return _check(
            "conflict",
            T(
                "A {kind} named {name} exists, made by {whose}.",
                kind=T(KIND_WORDS[step.kind]) if step.kind in KIND_WORDS else step.kind.replace("_", " "),
                name=step.name,
                whose=whose,
            ),
        )
    desired = step.body or {}
    if step.kind == "role":
        desired = merge_role(now, desired)
    elif step.kind == "role_mapping":
        desired = merge_role_mapping(now, desired)
    before, after = digest(step.kind, now), digest(step.kind, desired)
    if before == after:
        return _check("unchanged")
    body = desired if step.kind in ("role", "role_mapping") else None
    return _check("update", changed=changed_paths(before, after), current=before, body=body)


async def dry_run(
    es: ESClient, steps: list[Step], project: str, number: str, priority: int
) -> dict[str, Any]:
    checks: dict[str, dict[str, Any]] = {}
    templates: list[dict[str, Any]] | None = None
    template: str | None = None  # the index template of the dataset being set up
    for step in steps:
        if step.kind == "index_template":
            template = step.name
        now = await current(es, step)
        check = compare(step, now, project, number, template if step.kind == "data_stream" else None)
        if step.kind == "index_template" and check["action"] != "conflict":
            if templates is None:
                templates = ((await _get(es, "/_index_template")) or {}).get("index_templates") or []
            check = _precedence(step, templates, priority) or check
        if step.kind == "data_stream" and check["action"] == "create":
            found = await _resolve(es, step.name)
            if found.get("indices") or found.get("aliases"):
                check = _check(
                    "conflict",
                    T(
                        "An index or alias named {name} exists: a data stream cannot.",
                        name=step.name,
                    ),
                )
        if step.kind == "index" and check["action"] == "create":
            alias = next(iter((step.body or {}).get("aliases") or {}), "")
            found = await _resolve(es, alias)
            taken = [i["name"] for i in found.get("indices", [])] + [
                d["name"] for d in found.get("data_streams", [])
            ]
            pointing = [i for a in found.get("aliases", []) for i in a.get("indices", [])]
            if taken:
                check = _check("conflict", T("{alias} is already an index or data stream name.", alias=alias))
            elif pointing:
                check = _check(
                    "conflict",
                    T(
                        "The alias {alias} exists and points to {indices}.",
                        alias=alias,
                        indices=", ".join(pointing[:3]),
                    ),
                )
        checks[step.key] = check
    conflicts = sum(1 for c in checks.values() if c["action"] == "conflict")
    return {
        "ran_at": datetime.now(UTC).isoformat(),
        "steps": checks,
        "conflicts": conflicts,
        "changes": sum(1 for c in checks.values() if c["action"] in ("create", "update")),
    }


def _precedence(step: Step, templates: list[dict[str, Any]], priority: int) -> dict[str, Any] | None:
    """Another index template that would win (or clash) for the names this template is for."""
    targets = [p.replace("*", "1") for p in (step.body or {}).get("index_patterns", [])]
    for item in templates:
        name, body = item.get("name"), item.get("index_template") or {}
        if name == step.name:
            continue
        other = int(body.get("priority") or 0)
        if other < priority:
            continue
        if any(simple_match(p, t) for p in body.get("index_patterns") or [] for t in targets):
            if other == priority:
                return _check(
                    "conflict",
                    T(
                        "The template {name} has the same priority ({priority}) for these names.",
                        name=name,
                        priority=other,
                    ),
                )
            return _check(
                "conflict",
                T(
                    "The template {name} (priority {priority}) would be used instead.",
                    name=name,
                    priority=other,
                ),
            )
    return None


async def missing_privileges(es: ESClient, steps: list[Step], checks: dict[str, dict[str, Any]]) -> list[str]:
    """What the elevated account lacks for the steps that will run."""
    running = [s for s in steps if checks.get(s.key, {}).get("action") in ("create", "update")]
    cluster = sorted({CLUSTER_PRIVILEGE[s.kind] for s in running if s.kind in CLUSTER_PRIVILEGE})
    index: list[dict[str, Any]] = []
    streams = [s.name for s in running if s.kind == "data_stream"]
    if streams:
        index.append({"names": streams, "privileges": ["create_index"]})
    for s in running:
        if s.kind == "index":
            index.append(
                {"names": [s.name, *((s.body or {}).get("aliases") or {})], "privileges": ["manage"]}
            )
        if s.kind == "api_key":  # an API key gets at most what its creator has
            for descriptor in ((s.body or {}).get("role_descriptors") or {}).values():
                for entry in descriptor.get("indices") or []:
                    index.append({"names": entry["names"], "privileges": entry["privileges"]})
    if not cluster and not index:
        return []
    data = await es.post("/_security/user/_has_privileges", {"cluster": cluster, "index": index})
    missing = [f"cluster: {p}" for p, ok in (data.get("cluster") or {}).items() if not ok]
    for name, privileges in (data.get("index") or {}).items():
        missing += [f"{p} on {name}" for p, ok in privileges.items() if not ok]
    return missing


async def apply(
    es: ESClient, steps: list[Step], checks: dict[str, dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run the create and update steps in order, stopping at the first failure.
    Returns (results to keep, API keys to show once)."""
    results: list[dict[str, Any]] = []
    keys: list[dict[str, Any]] = []
    for step in steps:
        check = checks.get(step.key) or {"action": "create"}
        if check["action"] not in ("create", "update"):
            results.append({"key": step.key, "status": "skipped", "detail": to_json(T(check["action"]))})
            continue
        body = check.get("body") if check.get("body") is not None else step.body
        try:
            response = await es.request(step.method, step.path, json=body)
        except ESError as exc:
            results.append({"key": step.key, "status": "failed", "detail": f"{exc.error_type}: {exc.reason}"})
            break
        if step.kind == "api_key":
            encoded = (
                response.get("encoded")
                or base64.b64encode(f"{response['id']}:{response['api_key']}".encode()).decode()
            )
            keys.append(
                {
                    "name": response.get("name"),
                    "id": response.get("id"),
                    "encoded": encoded,
                    "expiration": response.get("expiration"),
                }
            )
            results.append(
                {
                    "key": step.key,
                    "status": "done",
                    "detail": to_json(T("key id {id}", id=response.get("id"))),
                }
            )
        else:
            results.append({"key": step.key, "status": "done", "detail": to_json(T(check["action"]))})
    return results, keys


def _verify_step(step: Step, now: Any, number: str) -> tuple[bool, Msg]:
    if now is None:
        return False, T("not on the cluster")
    if step.kind in TEMPLATE_KINDS:
        if digest(step.kind, now) == digest(step.kind, step.body):
            return True, T("as planned")
        return False, T("on the cluster, but different from the plan")
    if step.kind == "role":
        if covers_role(now, step.body or {}):
            return True, T("grants what the project needs")
        return False, T("does not grant everything the project needs")
    if step.kind == "role_mapping":
        wanted = (step.body or {}).get("rules", {}).get("any") or []
        have = (now.get("rules") or {}).get("any") or []
        ok = all(r in have for r in wanted) and set((step.body or {}).get("roles", [])) <= set(
            now.get("roles") or []
        )
        return (True, T("maps the AD groups")) if ok else (False, T("does not map every AD group"))
    if step.kind == "api_key":
        mine = [k for k in now if (k.get("metadata") or {}).get("request_id") == number]
        return (
            (True, T("active (id {id})", id=mine[0].get("id")))
            if mine
            else (False, T("no active key from this request"))
        )
    if step.kind == "index":
        alias = next(iter((step.body or {}).get("aliases") or {}), None)
        return (
            (
                True,
                T(
                    "exists",
                ),
            )
            if not alias or alias in (now.get("aliases") or {})
            else (False, T("alias missing"))
        )
    return True, T("exists")


async def verify(es: ESClient, steps: list[Step], number: str) -> list[dict[str, Any]]:
    out = []
    for step in steps:
        ok, detail = _verify_step(step, await current(es, step), number)
        out.append({"key": step.key, "ok": ok, "detail": to_json(detail)})
    return out
