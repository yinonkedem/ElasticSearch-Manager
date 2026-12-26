"""Automations: templates of Elasticsearch requests with fields to fill in, made by admins (a few built in).

A run fills the fields in, checks each request against the cluster with the portal's read-only account (dry
run: create, update, unchanged...), then applies them in order with an admin account typed for the run, or
gives them as a Kibana Dev Tools script. Values go into the parsed request body, never into JSON text, so a
value can never change the request's structure; a whole-string placeholder takes the value's type
("{{patterns}}" becomes a list, "{{days}}" a number).
"""

import json
import re
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Literal
from urllib.parse import quote

from pydantic import BaseModel, Field

from esm.es.client import ESClient, ESError
from esm.i18n import FSI, N_, PDI, raw, t

FieldKind = Literal["text", "name", "patterns", "group", "number", "choice", "role", "secret"]
MASK = "********"  # a secret's value wherever a run is shown or kept
KEY = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
PLACEHOLDER = re.compile(r"\{\{\s*([a-z][a-z0-9_]*)\s*\}\}")
NAME = re.compile(r"^[A-Za-z0-9_.@-]{1,200}$")
PATTERN = re.compile(r"^[a-z0-9.*][a-z0-9._*+-]{0,254}$")
SPLIT = re.compile(r"[\s,]+")
HEBREW = re.compile(r"[\u0590-\u05ff]")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class AutomationField(BaseModel):
    key: str = Field(min_length=1, max_length=40)
    label: str = Field(min_length=1, max_length=200)
    kind: FieldKind = "text"
    required: bool = True
    default: str | None = Field(default=None, max_length=1000)
    help: str | None = Field(default=None, max_length=500)
    options: list[str] = Field(default_factory=list, max_length=50)  # for "choice"


class AutomationStep(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    kind: Literal["request", "copy_role"] = "request"
    method: Literal["GET", "PUT", "POST"] = "PUT"
    path: str = Field(default="", max_length=500)
    body: Any = None  # JSON with {{field}} placeholders
    # copy_role: the role to copy, the new role's name, and the index patterns it gets instead of the source's
    source: str | None = Field(default=None, max_length=200)
    name: str | None = Field(default=None, max_length=200)
    patterns: str | None = Field(default=None, max_length=200)


class AutomationSpec(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    fields: list[AutomationField] = Field(default_factory=list, max_length=30)
    steps: list[AutomationStep] = Field(min_length=1, max_length=30)


class AutomationError(ValueError):
    """A run cannot go on; the message says why, in the reader's language."""


# ------------------------------------------------------------------ built in
_ROLE_MAPPING = {
    "kind": "request",
    "title": N_("Role mapping: {{group}} gets {{role}}"),
    "method": "PUT",
    "path": "_security/role_mapping/{{role}}",
    "body": {
        "enabled": True,
        "roles": ["{{role}}"],
        "rules": {"field": {"groups": "{{group}}"}},
        "metadata": {"managed_by": "esm"},
    },
}
_ROLE_FIELDS = [
    {"key": "role", "label": N_("New role"), "kind": "name", "help": N_("For example orders-readers.")},
    {
        "key": "patterns",
        "label": N_("Index patterns"),
        "kind": "patterns",
        "help": N_("One or more, separated by commas: orders-*, orders-archive-*"),
    },
    {
        "key": "group",
        "label": N_("AD group"),
        "kind": "group",
        "help": N_("The group's DN, as your role mappings name groups (CN=...,OU=...,DC=...)."),
    },
]
BUILTIN: dict[str, AutomationSpec] = {
    "ad-group-like-role": AutomationSpec.model_validate(
        {
            "name": N_("Access for an AD group, like an existing role"),
            "description": N_(
                "Copies the privileges of an existing role (indices, cluster, Kibana) to a new role for "
                "other index patterns, and gives the new role to an AD group. Every index privilege of the "
                "copied role applies to the new patterns."
            ),
            "fields": [
                {
                    "key": "source",
                    "label": N_("Copy the privileges of"),
                    "kind": "role",
                    "help": N_("A role on this cluster, for example your read-only role."),
                },
                *_ROLE_FIELDS,
            ],
            "steps": [
                {
                    "kind": "copy_role",
                    "title": N_("Role {{role}}, like {{source}}, for {{patterns}}"),
                    "source": "{{source}}",
                    "name": "{{role}}",
                    "patterns": "{{patterns}}",
                },
                _ROLE_MAPPING,
            ],
        }
    ),
    "ad-group-read-only": AutomationSpec.model_validate(
        {
            "name": N_("Read-only access for an AD group"),
            "description": N_(
                "A role that may search and read the given index patterns (read, view_index_metadata), given "
                "to an AD group."
            ),
            "fields": _ROLE_FIELDS,
            "steps": [
                {
                    "title": N_("Role {{role}}: read {{patterns}}"),
                    "method": "PUT",
                    "path": "_security/role/{{role}}",
                    "body": {
                        "indices": [
                            {"names": ["{{patterns}}"], "privileges": ["read", "view_index_metadata"]}
                        ],
                        "metadata": {"managed_by": "esm"},
                    },
                },
                _ROLE_MAPPING,
            ],
        }
    ),
    "s3-repository": AutomationSpec.model_validate(
        {
            "name": N_("Snapshot repository on S3"),
            "description": N_(
                "Registers an S3 bucket (or S3-compatible storage) as a snapshot repository. First put the "
                "bucket's keys in every node's keystore (s3.client.<client>.access_key and secret_key) and "
                "reload the secure settings: the keys never pass through ES Manager."
            ),
            "fields": [
                {"key": "name", "label": N_("Repository name"), "kind": "name"},
                {"key": "bucket", "label": N_("Bucket"), "kind": "text"},
                {"key": "client", "label": N_("S3 client"), "kind": "text", "default": "default"},
                {"key": "base_path", "label": N_("Folder in the bucket"), "kind": "text", "required": False},
            ],
            "steps": [
                {
                    "title": N_("Repository {{name}} on the bucket {{bucket}}"),
                    "method": "PUT",
                    "path": "_snapshot/{{name}}",
                    "body": {
                        "type": "s3",
                        "settings": {
                            "bucket": "{{bucket}}",
                            "client": "{{client}}",
                            "base_path": "{{base_path}}",
                        },
                    },
                }
            ],
        }
    ),
    "ilm-delete-after": AutomationSpec.model_validate(
        {
            "name": N_("Lifecycle policy: roll over, then delete after some days"),
            "description": N_(
                "Rolls the index over by size or age, and deletes it the given number of days after its "
                "rollover."
            ),
            "fields": [
                {"key": "name", "label": N_("Policy name"), "kind": "name"},
                {"key": "rollover_size", "label": N_("Roll over at (per primary shard)"), "default": "50gb"},
                {"key": "rollover_age", "label": N_("Or after"), "default": "7d"},
                {"key": "delete_days", "label": N_("Delete after (days)"), "kind": "number", "default": "30"},
            ],
            "steps": [
                {
                    "title": N_("Lifecycle policy {{name}}"),
                    "method": "PUT",
                    "path": "_ilm/policy/{{name}}",
                    "body": {
                        "policy": {
                            "phases": {
                                "hot": {
                                    "actions": {
                                        "rollover": {
                                            "max_primary_shard_size": "{{rollover_size}}",
                                            "max_age": "{{rollover_age}}",
                                        }
                                    }
                                },
                                "delete": {"min_age": "{{delete_days}}d", "actions": {"delete": {}}},
                            },
                            "_meta": {"managed_by": "esm"},
                        }
                    },
                }
            ],
        }
    ),
    # The fixes of the Troubleshooting page (esm.troubleshooting): each one request, filled in from what the
    # scans found, and run like any automation (dry run, then an admin account for the run).
    "remove-disk-block": AutomationSpec.model_validate(
        {
            "name": N_("Remove the disk write block from indices"),
            "description": N_(
                "Removes the block Elasticsearch puts on every index of a node that passed the flood-stage "
                "disk watermark (index.blocks.read_only_allow_delete). Free disk space first: while the disk "
                "is still that full, Elasticsearch puts the block back. A write block set on purpose "
                "(index.blocks.write) stays."
            ),
            "fields": [{"key": "indices", "label": N_("Indices"), "kind": "patterns"}],
            "steps": [
                {
                    "title": N_("Remove the disk block from {{indices}}"),
                    "method": "PUT",
                    "path": "{{indices}}/_settings",
                    "body": {"index.blocks.read_only_allow_delete": None},
                }
            ],
        }
    ),
    "retry-failed-shards": AutomationSpec.model_validate(
        {
            "name": N_("Retry shards that failed to allocate"),
            "description": N_(
                "Elasticsearch stops trying to allocate a shard after 5 failed attempts. Once the cause is "
                "fixed (disk space, a node back, a setting), this tries them again."
            ),
            "steps": [
                {
                    "title": N_("Retry the failed shard allocations"),
                    "method": "POST",
                    "path": "_cluster/reroute?retry_failed=true",
                }
            ],
        }
    ),
    "enable-allocation": AutomationSpec.model_validate(
        {
            "name": N_("Switch shard allocation back on"),
            "description": N_(
                "Removes cluster.routing.allocation.enable (persistent and transient), as after a restart or "
                "an upgrade: every shard may be allocated again."
            ),
            "steps": [
                {
                    "title": N_("Shard allocation back to all"),
                    "method": "PUT",
                    "path": "_cluster/settings",
                    "body": {
                        "persistent": {"cluster.routing.allocation.enable": None},
                        "transient": {"cluster.routing.allocation.enable": None},
                    },
                }
            ],
        }
    ),
    "retry-lifecycle": AutomationSpec.model_validate(
        {
            "name": N_("Retry the failed lifecycle step"),
            "description": N_(
                "Runs the failed ILM step of the indices again. Fix the cause first (the error says it, for "
                "example a missing rollover alias)."
            ),
            "fields": [{"key": "indices", "label": N_("Indices"), "kind": "patterns"}],
            "steps": [
                {
                    "title": N_("Retry the lifecycle of {{indices}}"),
                    "method": "POST",
                    "path": "{{indices}}/_ilm/retry",
                }
            ],
        }
    ),
    "clear-fielddata": AutomationSpec.model_validate(
        {
            "name": N_("Clear the fielddata cache"),
            "description": N_(
                "Frees the heap that fielddata (sorting or aggregating on text fields) holds. It fills again "
                "with the same searches: fix the mapping or the search too."
            ),
            "steps": [
                {
                    "title": N_("Clear the fielddata cache"),
                    "method": "POST",
                    "path": "_cache/clear?fielddata=true",
                }
            ],
        }
    ),
    "cancel-task": AutomationSpec.model_validate(
        {
            "name": N_("Cancel a running search or task"),
            "description": N_(
                "Cancels one task, for example a search that keeps a node's CPU busy. Find its id with GET "
                "_tasks?actions=*search*&detailed."
            ),
            "fields": [
                {
                    "key": "task",
                    "label": N_("Task id"),
                    "help": N_(
                        "As GET _tasks shows it: the node id, a colon and a number "
                        "(oTUltX4IQMOUUVeiohTt8A:12345)."
                    ),
                }
            ],
            "steps": [
                {"title": N_("Cancel the task {{task}}"), "method": "POST", "path": "_tasks/{{task}}/_cancel"}
            ],
        }
    ),
    "run-snapshot-policy": AutomationSpec.model_validate(
        {
            "name": N_("Take a snapshot now with a policy"),
            "description": N_(
                "Runs a snapshot lifecycle (SLM) policy now, for example after fixing why its last run "
                "failed."
            ),
            "fields": [{"key": "policy", "label": N_("Snapshot policy"), "kind": "name"}],
            "steps": [
                {
                    "title": N_("Run the snapshot policy {{policy}}"),
                    "method": "POST",
                    "path": "_slm/policy/{{policy}}/_execute",
                }
            ],
        }
    ),
}


def shown(spec: AutomationSpec, builtin: bool) -> AutomationSpec:
    """A built-in automation's texts in the reader's language (saved ones are shown as their author wrote)."""
    if not builtin:
        return spec
    return spec.model_copy(
        update={
            "name": t(spec.name),
            "description": t(spec.description) if spec.description else None,
            "fields": [
                f.model_copy(update={"label": t(f.label), "help": t(f.help) if f.help else None})
                for f in spec.fields
            ],
            "steps": [s.model_copy(update={"title": raw(s.title)}) for s in spec.steps],
        }
    )


# ------------------------------------------------------------------ checking a template
def placeholders(node: Any) -> set[str]:
    if isinstance(node, str):
        return set(PLACEHOLDER.findall(node))
    if isinstance(node, list):
        return set().union(*(placeholders(item) for item in node)) if node else set()
    if isinstance(node, dict):
        return set().union(*(placeholders(k) | placeholders(v) for k, v in node.items())) if node else set()
    return set()


def spec_problems(spec: AutomationSpec) -> list[str]:
    """What is wrong with a template an admin saves (empty: it may be saved)."""
    problems: list[str] = []
    keys = [f.key for f in spec.fields]
    for key in keys:
        if not KEY.match(key):
            problems.append(
                t("Field key {key}: lowercase letters, digits and _, starting with a letter", key=key),
            )
    for key in sorted({k for k in keys if keys.count(k) > 1}):
        problems.append(t("Field key {key} is used twice", key=key))
    for f in spec.fields:
        if f.kind == "choice" and not f.options:
            problems.append(t("Field {key}: a choice needs its options", key=f.key))
        if f.kind == "secret" and f.default:
            problems.append(t("Field {key}: a secret cannot have a default value", key=f.key))
    for number, step in enumerate(spec.steps, start=1):
        if step.kind == "copy_role":
            if not (step.source and step.name and step.patterns):
                problems.append(
                    t(
                        "Step {number}: copying a role needs the role, the new name and the patterns",
                        number=number,
                    ),
                )
            used = placeholders([step.title, step.source, step.name, step.patterns])
        else:
            path = step.path.strip().lstrip("/")
            if not path or path.startswith(("http:", "https:")) or ".." in path:
                problems.append(
                    t(
                        "Step {number}: give the API path, such as {example}",
                        number=number,
                        example="_security/role/{{role}}",
                    ),
                )
            if step.method == "GET" and step.body is not None:
                problems.append(t("Step {number}: a GET request has no body", number=number))
            if step.body is not None and not isinstance(step.body, dict | list):
                problems.append(t("Step {number}: the body must be a JSON object", number=number))
            used = placeholders([step.title, step.path, step.body])
        for key in sorted(used - set(keys)):
            problems.append(
                t("Step {number}: {field} is not one of the fields", number=number, field="{{" + key + "}}"),
            )
    return problems


# ------------------------------------------------------------------ filling it in
def parse_values(spec: AutomationSpec, given: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """The values with their types (patterns as a list, numbers as numbers), and a problem per field."""
    values: dict[str, Any] = {}
    problems: dict[str, str] = {}
    for f in spec.fields:
        text = str(given.get(f.key) if given.get(f.key) is not None else (f.default or ""))
        if f.kind != "secret":  # a password is taken exactly as typed
            text = text.strip()
        if not text.strip():
            if f.required:
                problems[f.key] = t("Required")
            values[f.key] = [] if f.kind == "patterns" else ""
            continue
        if CONTROL.search(text) or len(text) > 1000:
            problems[f.key] = t("Not a valid value")
        elif f.kind in ("name", "role") and not NAME.match(text):
            problems[f.key] = t("Letters, digits and . _ @ - only, without spaces")
        elif f.kind == "patterns":
            patterns = [p for p in SPLIT.split(text) if p]
            bad = [p for p in patterns if not PATTERN.match(p)]
            if bad:
                problems[f.key] = t(
                    "Not an index pattern: {patterns} (lowercase letters, digits, - _ . + and *)",
                    patterns=", ".join(bad[:3]),
                )
            values[f.key] = list(dict.fromkeys(patterns))
            continue
        elif f.kind == "number":
            if not text.isdigit():
                problems[f.key] = t("A whole number")
            else:
                values[f.key] = int(text)
                continue
        elif f.kind == "choice" and text not in f.options:
            problems[f.key] = t("Choose one of the options")
        elif f.kind == "group" and len(text) > 512:
            problems[f.key] = t("Not a valid value")
        values[f.key] = text
    return values, problems


def secret_values(spec: AutomationSpec, values: dict[str, Any]) -> list[str]:
    """What was typed in the secret fields (passwords): sent to Elasticsearch, never kept or shown."""
    return [str(values[f.key]) for f in spec.fields if f.kind == "secret" and values.get(f.key)]


def masked_values(spec: AutomationSpec, values: dict[str, Any]) -> dict[str, Any]:
    """The values of a run as they are kept and shown: the secret fields as ********."""
    secret = {f.key for f in spec.fields if f.kind == "secret"}
    return {key: (MASK if key in secret and value else value) for key, value in values.items()}


def hide(node: Any, secrets: list[str]) -> Any:
    """`node` with every secret replaced by ********, as typed and as it went into a path (URL-encoded)."""
    if not secrets:
        return node
    forms = sorted(
        {form for secret in secrets for form in (secret, quote(secret, safe=",*"))}, key=len, reverse=True
    )

    def walk(item: Any) -> Any:
        if isinstance(item, str):
            for form in forms:
                item = item.replace(form, MASK)
            return item
        if isinstance(item, list):
            return [walk(part) for part in item]
        if isinstance(item, dict):
            return {walk(key) if isinstance(key, str) else key: walk(value) for key, value in item.items()}
        return item

    return walk(node)


def hidden(requests: list["Request"], secrets: list[str]) -> list["Request"]:
    """The requests of a run as they are shown and kept: secrets as ********."""
    if not secrets:
        return requests
    return [
        replace(r, title=hide(r.title, secrets), path=hide(r.path, secrets), body=hide(r.body, secrets))
        for r in requests
    ]


def as_text(value: Any) -> str:
    return ",".join(str(v) for v in value) if isinstance(value, list) else str(value)


def fill(node: Any, values: dict[str, Any]) -> Any:
    """The template with the values in it: a string that is only "{{key}}" takes the value as it is (a list,
    a number); in a longer string the value is text; a list item "{{patterns}}" spreads into its list."""
    if isinstance(node, str):
        whole = PLACEHOLDER.fullmatch(node.strip())
        if whole and whole[1] in values:
            return values[whole[1]]
        return PLACEHOLDER.sub(lambda m: as_text(values[m[1]]) if m[1] in values else m[0], node)
    if isinstance(node, list):
        out: list[Any] = []
        for item in node:
            whole = PLACEHOLDER.fullmatch(item.strip()) if isinstance(item, str) else None
            if whole and isinstance(values.get(whole[1]), list):
                out.extend(values[whole[1]])
            else:
                out.append(fill(item, values))
        return out
    if isinstance(node, dict):
        return {
            (as_text(fill(k, values)) if isinstance(k, str) else k): fill(v, values) for k, v in node.items()
        }
    return node


def fill_title(title: str, values: dict[str, Any]) -> str:
    """A step's title with the values in it; in a Hebrew title each value keeps its own direction."""
    rtl = bool(HEBREW.search(title))

    def value(match: re.Match[str]) -> str:
        if match[1] not in values:
            return match[0]
        text = as_text(values[match[1]])
        return f"{FSI}{text}{PDI}" if rtl else text

    return PLACEHOLDER.sub(value, title)


def fill_path(path: str, values: dict[str, Any]) -> str:
    """The API path with the values in it, each one URL-encoded (a comma-separated list stays a list)."""
    filled = PLACEHOLDER.sub(
        lambda m: quote(as_text(values[m[1]]), safe=",*") if m[1] in values else m[0], path.strip()
    )
    return filled.lstrip("/")


OBJECTS = [  # API paths of named objects: a dry run reads the object and compares
    (re.compile(r"^_security/role/(?P<name>[^/?]+)$"), "role"),
    (re.compile(r"^_security/role_mapping/(?P<name>[^/?]+)$"), "role_mapping"),
    (re.compile(r"^_index_template/(?P<name>[^/?]+)$"), "index_template"),
    (re.compile(r"^_component_template/(?P<name>[^/?]+)$"), "component_template"),
    (re.compile(r"^_ilm/policy/(?P<name>[^/?]+)$"), "lifecycle"),
    (re.compile(r"^_ingest/pipeline/(?P<name>[^/?]+)$"), "pipeline"),
    (re.compile(r"^_snapshot/(?P<name>[^/?]+)$"), "repository"),
    (re.compile(r"^_slm/policy/(?P<name>[^/?]+)$"), "slm_policy"),
]


@dataclass
class Request:
    number: int
    title: str
    method: str
    path: str
    body: Any = None
    kind: str | None = None  # an object kind (role, lifecycle...) when the path names one
    name: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Request":
        return cls(
            number=int(data.get("number") or 0),
            title=str(data.get("title") or ""),
            method=str(data.get("method") or ""),
            path=str(data.get("path") or ""),
            body=data.get("body"),
            kind=data.get("kind"),
            name=data.get("name"),
        )


def _object(path: str) -> tuple[str | None, str | None]:
    for pattern, kind in OBJECTS:
        match = pattern.match(path)
        if match:
            return kind, match["name"]
    return None, None


def copied_role(role: dict[str, Any], patterns: list[str], source: str, automation: str) -> dict[str, Any]:
    """A role's definition for other index patterns: every index privilege applies to the new patterns."""
    body = {k: v for k, v in role.items() if k != "transient_metadata"}
    if role.get("indices"):
        body["indices"] = [{**entry, "names": list(patterns)} for entry in role["indices"]]
    metadata = {k: v for k, v in (role.get("metadata") or {}).items() if not str(k).startswith("_")}
    body["metadata"] = {**metadata, "managed_by": "esm", "automation": automation, "copied_from": source}
    return body


async def requests_of(
    spec: AutomationSpec, values: dict[str, Any], *, slug: str, builtin: bool, es: ESClient
) -> list[Request]:
    """The requests of a run, values filled in. Copying a role reads the role with the portal's account."""
    out: list[Request] = []
    for number, step in enumerate(spec.steps, start=1):
        title = fill_title(raw(step.title) if builtin else step.title, values)
        if step.kind == "copy_role":
            source = as_text(fill(step.source or "", values))
            name = as_text(fill(step.name or "", values))
            patterns = fill(step.patterns or "", values)
            patterns = (
                patterns if isinstance(patterns, list) else [p for p in SPLIT.split(str(patterns)) if p]
            )
            try:
                data = await es.get(f"/_security/role/{quote(source, safe='')}")
            except ESError as exc:
                if exc.status == 404:
                    raise AutomationError(t("The role {role} is not on this cluster", role=source)) from exc
                raise
            role = (data or {}).get(source)
            if not isinstance(role, dict):
                raise AutomationError(t("The role {role} is not on this cluster", role=source))
            body = copied_role(role, patterns, source, slug)
            out.append(
                Request(number, title, "PUT", f"_security/role/{quote(name, safe='')}", body, "role", name)
            )
            continue
        path = fill_path(step.path, values)
        kind, target = _object(path) if step.method == "PUT" else (None, None)
        out.append(Request(number, title, step.method, path, fill(step.body, values), kind, target))
    return out


# ------------------------------------------------------------------ dry run, apply, script
def _current(kind: str, name: str, data: Any) -> Any:
    """The object as GET returns it, without its wrapper."""
    data = data or {}
    if kind == "index_template":
        found = [t_["index_template"] for t_ in data.get("index_templates") or [] if t_.get("name") == name]
        return found[0] if found else None
    if kind == "component_template":
        found = [
            c["component_template"] for c in data.get("component_templates") or [] if c.get("name") == name
        ]
        return found[0] if found else None
    item = data.get(name)
    if kind == "slm_policy" and isinstance(item, dict):
        return item.get("policy")
    return item


def _scalar(value: Any) -> Any:
    return str(value).lower() if isinstance(value, bool | int | float) else value


def differences(current: Any, desired: Any, prefix: str = "", limit: int = 20) -> list[str]:
    """Where the object on the cluster differs from what the request sets (only what the request sets)."""
    if isinstance(desired, dict):
        if not isinstance(current, dict):
            return [prefix.rstrip(".") or "(all)"]
        out: list[str] = []
        for key, value in desired.items():
            if key in ("metadata", "_meta") and isinstance(value, dict):
                continue  # ES Manager's own marks
            out.extend(differences(current.get(key), value, f"{prefix}{key}.", limit))
            if len(out) >= limit:
                break
        return out[:limit]
    if isinstance(desired, list) and isinstance(current, list) and len(desired) == len(current):
        out = []
        for i, (have, want) in enumerate(zip(current, desired, strict=True)):
            out.extend(differences(have, want, f"{prefix}{i}.", limit))
        return out[:limit]
    return [] if _scalar(current) == _scalar(desired) else [prefix.rstrip(".") or "(all)"]


async def dry_run(es: ESClient, requests: list[Request]) -> list[dict[str, Any]]:
    """Each request against the cluster, read with the portal's account: create, update (and what), unchanged,
    read (a GET, run now), run (a POST, nothing to compare), or unknown (the portal may not read it)."""
    out: list[dict[str, Any]] = []
    for request in requests:
        check: dict[str, Any] = {"number": request.number}
        try:
            if request.method == "GET":
                data = await es.get("/" + request.path)
                check |= {"action": "read", "response": _short(data)}
            elif request.kind and request.name:
                try:
                    data = await es.get("/" + request.path)
                    now = _current(request.kind, request.name, data)
                except ESError as exc:
                    if exc.status != 404:
                        raise
                    now = None
                if now is None:
                    check |= {"action": "create"}
                else:
                    changed = differences(now, request.body or {})
                    check |= {
                        "action": "update" if changed else "unchanged",
                        "changed": changed,
                        "current": now,
                    }
            else:
                check |= {"action": "run"}
        except ESError as exc:
            reason = f"{exc.error_type}: {exc.reason}"[:300]
            check |= {"action": "unknown", "reason": reason}
        out.append(check)
    return out


async def apply(
    es: ESClient, requests: list[Request], checks: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run the requests in order with the admin account, stopping at the first failure; unchanged objects are
    skipped. Returns the results to keep and the API keys made (shown once, never kept)."""
    actions = {c["number"]: c.get("action") for c in checks}
    results: list[dict[str, Any]] = []
    keys: list[dict[str, Any]] = []
    for request in requests:
        if actions.get(request.number) == "unchanged":
            results.append({"number": request.number, "status": "skipped"})
            continue
        try:
            response = await es.request(request.method, "/" + request.path, json=request.body)
        except ESError as exc:
            results.append(
                {
                    "number": request.number,
                    "status": "failed",
                    "detail": f"{exc.error_type}: {exc.reason}"[:500],
                }
            )
            break
        if isinstance(response, dict) and response.get("api_key") and response.get("id"):
            keys.append(
                {
                    "name": response.get("name"),
                    "id": response.get("id"),
                    "encoded": response.get("encoded") or "",
                    "expiration": response.get("expiration"),
                }
            )
            response = {"id": response.get("id"), "name": response.get("name")}  # the secret is never kept
        results.append({"number": request.number, "status": "done", "response": _short(response)})
    return results, keys


def _short(response: Any) -> Any:
    text = json.dumps(response, ensure_ascii=False, default=str)
    return response if len(text) <= 2000 else text[:2000] + "…"


def script(name: str, cluster: str, requests: list[Request], header: list[str]) -> str:
    """The requests for Kibana Dev Tools, to run by hand."""
    lines = [f"# {line}" for line in [f"ES Manager automation: {name}", f"Cluster: {cluster}", *header]]
    for request in requests:
        lines += ["", f"# {request.number}. {request.title}", f"{request.method} {request.path}"]
        if request.body is not None:
            lines.append(json.dumps(request.body, indent=2, ensure_ascii=False))
    return "\n".join(lines) + "\n"


@dataclass
class Run:
    """What one run did, for its record."""

    requests: list[Request]
    checks: list[dict[str, Any]] = field(default_factory=list)
    results: list[dict[str, Any]] | None = None
