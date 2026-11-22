"""The ordered Elasticsearch calls that set up an approved request on one cluster, and scripts made of them.

Every step can be repeated safely. Before anything is applied, a dry run compares each step with what is
on the cluster (see `provision.py`): create, update, unchanged, exists (data streams, indices and API keys
are never created twice), or conflict (a same-named object that ES Manager does not manage for this project).
"""

import json
import re
from dataclasses import asdict, dataclass
from typing import Any

from esm.i18n import Join, Msg, T
from esm.onboarding.form import RequestForm
from esm.onboarding.recommend import DatasetSetup, Overrides

WRITE_DATA_STREAM = ["auto_configure", "create_doc"]  # append only, and create the stream if it is missing
WRITE_INDEX = ["read", "view_index_metadata", "write"]  # change and delete documents by id
READ = ["read", "view_index_metadata"]
MONITOR_INGEST = frozenset({"logstash", "beats"})  # these check the cluster's version and license first
CLUSTER_PRIVILEGE = {
    "lifecycle": "manage_ilm",
    "pipeline": "manage_pipeline",
    "component_template": "manage_index_templates",
    "index_template": "manage_index_templates",
    "role": "manage_security",
    "role_mapping": "manage_security",
    "api_key": "manage_own_api_key",
    "delete_role": "manage_security",
    "delete_role_mapping": "manage_security",
    "invalidate_keys": "manage_api_key",
}
RETIRE_KINDS = frozenset({"invalidate_keys", "delete_role_mapping", "delete_role"})
CREATE_ONCE = frozenset({"data_stream", "index", "api_key"})


@dataclass
class Step:
    kind: str
    name: str
    method: str
    path: str
    body: dict[str, Any] | None
    # The title in English (the scripts use it: Kibana and terminals do not lay out Hebrew), and as a message,
    # shown in the portal in each reader's language.
    title: str
    title_msg: dict[str, Any] | None = None

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.name}"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "Step":
        return cls(
            kind=str(value["kind"]),
            name=str(value["name"]),
            method=str(value["method"]),
            path=str(value["path"]),
            body=value.get("body"),
            title=str(value.get("title") or ""),
            title_msg=value.get("title_msg"),
        )


def _step(kind: str, name: str, method: str, path: str, body: dict[str, Any] | None, title: Msg) -> Step:
    return Step(kind, name, method, path, body, title.render("en"), title.as_json())


def meta(project: str, number: str) -> dict[str, Any]:
    return {"managed_by": "esm", "project": project, "request_id": number}


def role_bodies(form: RequestForm, setups: list[DatasetSetup]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(writer, reader) privileges for the project's datasets."""
    streams = sorted(s.name for s in setups if s.kind == "data_stream")
    aliases = sorted(n for s in setups if s.kind == "index" for n in (s.name, f"{s.name}-v*"))
    writer_indices = []
    if streams:
        writer_indices.append({"names": streams, "privileges": WRITE_DATA_STREAM})
    if aliases:
        writer_indices.append({"names": aliases, "privileges": WRITE_INDEX})
    cluster = ["monitor"] if any(d.ingest in MONITOR_INGEST for d in form.datasets) else []
    writer = {"cluster": cluster, "indices": writer_indices}
    reader = {"cluster": [], "indices": [{"names": streams + aliases, "privileges": READ}]}
    return writer, reader


def build_steps(
    form: RequestForm,
    setups: list[DatasetSetup],
    overrides: Overrides,
    number: str,
    groups: list[str],
    *,
    existing: frozenset[str] = frozenset(),
) -> list[Step]:
    """The setup of a request. `existing`: for a change request, the datasets already set up; their new fields
    are added to the data at once, and API keys are made only when the team asks for new ones."""
    change = bool(existing)
    project = form.project.slug
    m = meta(project, number)
    steps: list[Step] = []
    for s in setups:
        if s.lifecycle and s.lifecycle_policy:
            days = s.lifecycle["phases"]["delete"]["min_age"]
            steps.append(
                _step(
                    "lifecycle",
                    s.lifecycle_policy,
                    "PUT",
                    f"/_ilm/policy/{s.lifecycle_policy}",
                    {"policy": s.lifecycle},
                    T(
                        "Lifecycle of {name}: rollover, deletion {days} after rollover",
                        name=s.name,
                        days=days,
                    ),
                )
            )
        if s.pipeline and s.pipeline_name:
            steps.append(
                _step(
                    "pipeline",
                    s.pipeline_name,
                    "PUT",
                    f"/_ingest/pipeline/{s.pipeline_name}",
                    s.pipeline,
                    T("Ingest pipeline of {name}: @timestamp from the team's time field", name=s.name),
                )
            )
        settings_name, mappings_name = f"{s.template}@settings", f"{s.template}@mappings"
        steps.append(
            _step(
                "component_template",
                settings_name,
                "PUT",
                f"/_component_template/{settings_name}",
                {"template": {"settings": s.settings}, "_meta": m},
                T(
                    "Settings of {name}: {parts}",
                    name=s.name,
                    parts=Join(
                        ", ",
                        [
                            T("shards, replicas"),
                            T("{mode} mode", mode=s.index_mode) if s.index_mode != "standard" else "",
                            T("lifecycle") if s.lifecycle_policy else "",
                        ],
                    ),
                ),
            )
        )
        steps.append(
            _step(
                "component_template",
                mappings_name,
                "PUT",
                f"/_component_template/{mappings_name}",
                {"template": {"mappings": s.mapping}, "_meta": m},
                T("Mappings of {name}: its fields and their types", name=s.name),
            )
        )
        template: dict[str, Any] = {
            "index_patterns": s.patterns,
            "composed_of": [mappings_name, settings_name],
            "priority": overrides.template_priority,
            "_meta": m,
        }
        if s.kind == "data_stream":
            template["data_stream"] = {}
        steps.append(
            _step(
                "index_template",
                s.template,
                "PUT",
                f"/_index_template/{s.template}",
                template,
                T("Index template of {name}", name=s.name),
            )
        )
        if s.kind == "data_stream":
            steps.append(
                _step(
                    "data_stream",
                    s.name,
                    "PUT",
                    f"/_data_stream/{s.name}",
                    None,
                    T("The data stream {name}", name=s.name),
                )
            )
        elif s.first_index:
            steps.append(
                _step(
                    "index",
                    s.first_index,
                    "PUT",
                    f"/{s.first_index}",
                    {"aliases": {s.name: {"is_write_index": True}}},
                    T("The index {index}, behind the alias {alias}", index=s.first_index, alias=s.name),
                )
            )
        if s.dataset in existing:
            # The template makes the next indices; new fields go into the data being written now too.
            only_write = "?write_index_only=true" if s.kind == "data_stream" else ""
            steps.append(
                _step(
                    "mapping",
                    s.name,
                    "PUT",
                    f"/{s.name}/_mapping{only_write}",
                    {"properties": (s.mapping or {}).get("properties") or {}},
                    T("New fields of {name}, in the data being written now", name=s.name),
                )
            )

    writer, reader = role_bodies(form, setups)
    role_meta = {"managed_by": "esm", "project": project, "request_ids": [number]}
    for suffix, body, who in (
        ("writer", writer, T("Role for the applications that write")),
        ("reader", reader, T("Role for the readers")),
    ):
        steps.append(
            _step(
                "role",
                f"{project}-{suffix}",
                "PUT",
                f"/_security/role/{project}-{suffix}",
                {**body, "metadata": role_meta},
                who,
            )
        )
    if groups:
        steps.append(
            _step(
                "role_mapping",
                f"{project}-readers",
                "PUT",
                f"/_security/role_mapping/{project}-readers",
                {
                    "enabled": True,
                    "roles": [f"{project}-reader"],
                    "rules": {"any": [{"field": {"groups": dn}} for dn in groups]},
                    "metadata": role_meta,
                },
                T("AD groups whose members get the reader role"),
            )
        )
    days = overrides.key_expiration_days
    for wanted, suffix, body in (
        (form.access.writer_key, "writer", writer),
        (form.access.reader_key, "reader", reader),
    ):
        if wanted and (not change or form.access.new_keys):
            steps.append(
                _step(
                    "api_key",
                    f"{project}-{suffix}",
                    "POST",
                    "/_security/api_key",
                    {
                        "name": f"{project}-{suffix}",
                        "expiration": f"{days}d",
                        "role_descriptors": {f"{project}-{suffix}": body},
                        "metadata": m,
                    },
                    T("API key for the writer application, valid {days} days", days=days)
                    if suffix == "writer"
                    else T("API key for the reader application, valid {days} days", days=days),
                )
            )
    return steps


def retire_steps(project: str, roles: list[str], mappings: list[str]) -> list[Step]:
    """A retire request: the project's access ends. Its data, templates and policies stay: only the DBA team
    deletes data. Invalidating keys and removing roles can be undone by setting them up again."""
    steps = [
        _step(
            "invalidate_keys",
            project,
            "DELETE",
            "/_security/api_key",
            None,
            T("Invalidate the API keys ES Manager made for {project}", project=project),
        )
    ]
    for name in mappings:
        steps.append(
            _step(
                "delete_role_mapping",
                name,
                "DELETE",
                f"/_security/role_mapping/{name}",
                None,
                T("Remove the role mapping {name}", name=name),
            )
        )
    for name in roles:
        steps.append(
            _step(
                "delete_role",
                name,
                "DELETE",
                f"/_security/role/{name}",
                None,
                T("Remove the role {name}", name=name),
            )
        )
    return steps


# ------------------------------------------------------------------ comparing with what is on the cluster
def flat_settings(settings: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Settings as Elasticsearch returns them, flattened: {"index.number_of_shards": "1"}."""
    out: dict[str, Any] = {}
    for key, value in (settings or {}).items():
        if isinstance(value, dict):
            out.update(flat_settings(value, f"{prefix}{key}."))
        elif isinstance(value, list):
            out[f"{prefix}{key}"] = [str(v) for v in value]
        else:
            out[f"{prefix}{key}"] = str(value).lower() if isinstance(value, bool) else str(value)
    return out


def _role_entries(indices: list[dict[str, Any]]) -> list[tuple[tuple[str, ...], tuple[str, ...]]]:
    return sorted(
        (tuple(sorted(e.get("names") or [])), tuple(sorted(e.get("privileges") or []))) for e in indices or []
    )


def _meta_of(meta: Any) -> Any:
    """_meta without the request number that last set it: a change request updates real changes only."""
    return {k: v for k, v in meta.items() if k != "request_id"} if isinstance(meta, dict) else meta


def digest(kind: str, body: dict[str, Any] | None) -> Any:
    """The parts of an object that matter, in a form that compares equal when nothing really changed."""
    body = body or {}
    if kind == "component_template":
        template = body.get("template") or {}
        return {
            "settings": flat_settings(template.get("settings") or {}),
            "mappings": template.get("mappings") or {},
            "_meta": _meta_of(body.get("_meta")),
        }
    if kind == "index_template":
        return {
            "index_patterns": sorted(body.get("index_patterns") or []),
            "composed_of": body.get("composed_of") or [],
            "priority": body.get("priority"),
            "data_stream": "data_stream" in body,
            "_meta": _meta_of(body.get("_meta")),
        }
    if kind == "lifecycle":
        policy = body.get("policy", body)
        phases = {}
        for name, phase in (policy.get("phases") or {}).items():
            actions = phase.get("actions") or {}
            phases[name] = {
                "min_age": phase.get("min_age", "0ms"),
                "actions": sorted(actions),
                "rollover": actions.get("rollover"),
            }
        return {"phases": phases, "_meta": _meta_of(policy.get("_meta"))}
    if kind == "pipeline":
        return {"processors": body.get("processors"), "_meta": _meta_of(body.get("_meta"))}
    if kind == "role":
        return {
            "cluster": sorted(body.get("cluster") or []),
            "indices": _role_entries(body.get("indices") or []),
        }
    if kind == "role_mapping":
        return {
            "roles": sorted(body.get("roles") or []),
            "rules": body.get("rules"),
            "enabled": body.get("enabled"),
        }
    return body


def changed_paths(current: Any, desired: Any, prefix: str = "", limit: int = 20) -> list[str]:
    if isinstance(current, dict) and isinstance(desired, dict):
        out: list[str] = []
        for key in sorted(set(current) | set(desired), key=str):
            out.extend(changed_paths(current.get(key), desired.get(key), f"{prefix}{key}.", limit))
            if len(out) >= limit:
                break
        return out[:limit]
    return [] if current == desired else [prefix.rstrip(".") or "(all)"]


def owner(kind: str, current: dict[str, Any]) -> tuple[str | None, str | None]:
    """(managed_by, project) recorded on an existing object."""
    if kind == "lifecycle":
        info = (current.get("policy", current) or {}).get("_meta") or {}
    elif kind in ("role", "role_mapping"):
        info = current.get("metadata") or {}
    else:
        info = current.get("_meta") or {}
    return info.get("managed_by"), info.get("project")


def merge_role(current: dict[str, Any], desired: dict[str, Any]) -> dict[str, Any]:
    """The project's role with this request's names added; other requests' names and anything else stay."""
    names: dict[tuple[str, ...], set[str]] = {}
    other: list[dict[str, Any]] = []
    for entry in (current.get("indices") or []) + (desired.get("indices") or []):
        extra = set(entry) - {"names", "privileges", "allow_restricted_indices"}
        if extra or entry.get("allow_restricted_indices"):
            other.append(entry)  # field or document level security: kept as it is
            continue
        names.setdefault(tuple(sorted(entry.get("privileges") or [])), set()).update(entry.get("names") or [])
    old = dict(current.get("metadata") or {})
    new = desired.get("metadata") or {}
    metadata = {**old, **{k: v for k, v in new.items() if k != "request_ids"}}
    metadata["request_ids"] = sorted(set(old.get("request_ids") or []) | set(new.get("request_ids") or []))
    merged: dict[str, Any] = {
        "cluster": sorted(set(current.get("cluster") or []) | set(desired.get("cluster") or [])),
        "indices": [{"names": sorted(n), "privileges": list(p)} for p, n in sorted(names.items())] + other,
        "metadata": metadata,
    }
    for key in ("applications", "run_as"):
        if current.get(key):
            merged[key] = current[key]
    return merged


def merge_role_mapping(current: dict[str, Any], desired: dict[str, Any]) -> dict[str, Any]:
    """Groups of earlier requests stay mapped."""
    rules = current.get("rules") or {}
    wanted = (desired.get("rules") or {}).get("any") or []
    if set(rules) == {"any"}:
        merged = list(rules["any"]) + [r for r in wanted if r not in rules["any"]]
        rules = {"any": merged}
    else:
        rules = desired.get("rules") or {}
    old = dict(current.get("metadata") or {})
    new = desired.get("metadata") or {}
    metadata = {**old, **{k: v for k, v in new.items() if k != "request_ids"}}
    metadata["request_ids"] = sorted(set(old.get("request_ids") or []) | set(new.get("request_ids") or []))
    return {
        **desired,
        "roles": sorted(set(current.get("roles") or []) | set(desired.get("roles") or [])),
        "rules": rules,
        "metadata": metadata,
    }


def covers_role(current: dict[str, Any], desired: dict[str, Any]) -> bool:
    """Does the role on the cluster grant at least what this request needs?"""
    have: dict[tuple[str, ...], set[str]] = {}
    for entry in current.get("indices") or []:
        have.setdefault(tuple(sorted(entry.get("privileges") or [])), set()).update(entry.get("names") or [])
    for entry in desired.get("indices") or []:
        if not set(entry.get("names") or []) <= have.get(tuple(sorted(entry.get("privileges") or [])), set()):
            return False
    return set(desired.get("cluster") or []) <= set(current.get("cluster") or [])


def simple_match(pattern: str, name: str) -> bool:
    """Elasticsearch index pattern matching: only * is a wildcard."""
    return re.fullmatch(".*".join(re.escape(p) for p in pattern.split("*")), name) is not None


# ------------------------------------------------------------------ scripts, for a DBA to run themselves
def _body_for(step: Step, check: dict[str, Any] | None) -> dict[str, Any] | None:
    if check and check.get("body") is not None:
        return dict(check["body"])
    return step.body


def devtools_script(steps: list[Step], checks: dict[str, dict[str, Any]], header: list[str]) -> str:
    lines = [f"# {h}" for h in header] + [
        "#",
        "# Run in Kibana > Dev Tools with an account that may manage index templates, ILM, ingest",
        "# pipelines and security. Every request can be run again; for a data stream or index that",
        "# already exists, 'resource_already_exists_exception' means it is done. Each POST",
        "# _security/api_key creates a new key: copy 'encoded' from its response, it is shown once.",
        "",
    ]
    for step in steps:
        lines.append(f"# {step.title}")
        lines.append(f"{step.method} {step.path.lstrip('/')}")
        body = _body_for(step, checks.get(step.key))
        if body is not None:
            lines.append(json.dumps(body, indent=2))
        lines.append("")
    return "\n".join(lines)


CURL_PRELUDE = r"""set -euo pipefail
: "${ES_URL:?Set ES_URL, for example https://es-node-1.example.local:9200}"
: "${ES_USER:?Set ES_USER: an account that may manage index templates, ILM, ingest pipelines and security}"
if [ -z "${ES_PASSWORD:-}" ]; then read -rsp "Password for $ES_USER: " ES_PASSWORD; echo; fi
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
umask 077
# The account goes in a file only this user can read, not on the command line.
password="${ES_PASSWORD//\\/\\\\}"; password="${password//\"/\\\"}"
user="${ES_USER//\\/\\\\}"; user="${user//\"/\\\"}"
printf 'user = "%s:%s"\n' "$user" "$password" > "$WORK/account"
CURL=(curl -sS -K "$WORK/account" -H 'Content-Type: application/json')
if [ -n "${ES_CA:-}" ]; then CURL+=(--cacert "$ES_CA"); fi

call() {  # method path title; the body (if any) comes on stdin
  echo "== $3"
  local code
  if [ "$1" = "PUT_EMPTY" ]; then
    code=$("${CURL[@]}" -o "$WORK/out" -w '%{http_code}' -X PUT "$ES_URL$2")
  else
    code=$("${CURL[@]}" -o "$WORK/out" -w '%{http_code}' -X "$1" "$ES_URL$2" --data-binary @-)
  fi
  cat "$WORK/out"; echo
  if [ "$code" -ge 300 ]; then
    echo "Failed with HTTP $code: stopping. Fix the cause and run again." >&2
    exit 1
  fi
}

exists() {  # path: 0 when Elasticsearch has it
  [ "$("${CURL[@]}" -o /dev/null -w '%{http_code}' "$ES_URL$1")" = "200" ]
}
"""


def curl_script(steps: list[Step], checks: dict[str, dict[str, Any]], header: list[str]) -> str:
    lines = ["#!/usr/bin/env bash"] + [f"# {h}" for h in header]
    lines += [
        "#",
        "# Usage: ES_URL=https://<node>:9200 ES_USER=<admin account> ES_CA=<ca.crt> bash <this file>",
        "# The password is asked for (or set ES_PASSWORD). The script can be run again: existing data",
        "# streams and indices are skipped, and API keys are created only when you answer yes.",
        "",
        CURL_PRELUDE,
    ]
    for step in steps:
        body = _body_for(step, checks.get(step.key))
        payload = json.dumps(body, indent=2) if body is not None else None
        title = step.title.replace('"', "'")
        if step.kind == "data_stream":
            lines.append(f'if exists "/_data_stream/{step.name}"; then echo "== {title}: exists"; else')
            lines.append(f'  call PUT_EMPTY "{step.path}" "{title}"')
            lines.append("fi")
        elif step.kind == "index":
            lines.append(f'if exists "/{step.name}"; then echo "== {title}: exists"; else')
            lines.append(f'  call PUT "{step.path}" "{title}" <<\'ESM_JSON\'')
            lines.append(f"{payload}\nESM_JSON")
            lines.append("fi")
        elif step.kind == "api_key":
            lines.append(f'read -rp "Create the API key {step.name} now? [y/N] " answer')
            lines.append('if [ "${answer:-n}" = "y" ]; then')
            lines.append(
                f"  call POST \"{step.path}\" \"{title} (copy 'encoded': it is shown once)\" <<'ESM_JSON'"
            )
            lines.append(f"{payload}\nESM_JSON")
            lines.append("fi")
        else:
            lines.append(f'call {step.method} "{step.path}" "{title}" <<\'ESM_JSON\'')
            lines.append(f"{payload}\nESM_JSON")
        lines.append("")
    lines.append('echo "Done. ES Manager checks the cluster and marks the request set up."')
    return "\n".join(lines) + "\n"
