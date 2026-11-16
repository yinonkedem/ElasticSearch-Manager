"""Index templates: the mapping a template gives new indices, and where each field of a real index came from.

A field of an index is either defined by its template, added by one of the template's dynamic templates,
added by Elasticsearch itself (data streams and logsdb add @timestamp and host.name), or added by plain
dynamic mapping - the uncontrolled kind that leads to mapping explosions and type conflicts.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from esm.catalog.mappings import OBJECT_TYPES, Field, diff_fields, flatten, setting_changes

# The JSON value behind a field type, as dynamic templates' match_mapping_type names it.
JSON_TYPES = {
    "text": "string",
    "keyword": "string",
    "match_only_text": "string",
    "wildcard": "string",
    "constant_keyword": "string",
    "search_as_you_type": "string",
    "long": "long",
    "integer": "long",
    "short": "long",
    "byte": "long",
    "unsigned_long": "long",
    "double": "double",
    "float": "double",
    "half_float": "double",
    "scaled_float": "double",
    "boolean": "boolean",
    "date": "date",
    "date_nanos": "date",
    "object": "object",
    "nested": "object",
    "binary": "binary",
}
TEMPLATE = "template"
DYNAMIC = "dynamic"
ELASTICSEARCH = "elasticsearch"
DYNAMIC_TEMPLATE = "dynamic_template:"  # followed by the dynamic template's name


def unwrap(mappings: dict[str, Any] | None) -> dict[str, Any]:
    """Mappings without the type name old legacy templates still wrap them in ({"_doc": {...}})."""
    mappings = mappings or {}
    if len(mappings) == 1 and "properties" not in mappings:
        (inner,) = mappings.values()
        if isinstance(inner, dict) and {"properties", "dynamic_templates", "dynamic"} & inner.keys():
            return inner
    return mappings


def _object_like(spec: dict[str, Any]) -> bool:
    return spec.get("type", "object") in ("object", "nested") and ("properties" in spec or "type" not in spec)


def _merge_properties(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for name, spec in overlay.items():
        prior = out.get(name)
        if isinstance(prior, dict) and isinstance(spec, dict) and _object_like(prior) and _object_like(spec):
            merged = {**prior, **{k: v for k, v in spec.items() if k != "properties"}}
            merged["properties"] = _merge_properties(
                prior.get("properties") or {}, spec.get("properties") or {}
            )
            out[name] = merged
        else:  # a field defined again is replaced as a whole
            out[name] = spec
    return out


def merge_mappings(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Compose mappings like Elasticsearch composes templates: objects merge field by field, a field defined
    again replaces the earlier definition, and dynamic templates replace same-named ones or are appended."""
    out = dict(base)
    for key, value in overlay.items():
        if key == "properties":
            out[key] = _merge_properties(base.get("properties") or {}, value or {})
        elif key == "dynamic_templates":
            by_name: dict[str, dict[str, Any]] = {}
            for entry in [*(base.get("dynamic_templates") or []), *(value or [])]:
                if isinstance(entry, dict) and len(entry) == 1:
                    by_name[next(iter(entry))] = entry
            out[key] = list(by_name.values())
        elif key == "runtime":
            out[key] = {**(base.get("runtime") or {}), **(value or {})}
        else:
            out[key] = value
    return out


@dataclass
class TemplateMapping:
    """What a template gives every new index it matches."""

    name: str
    kind: str  # index_template | legacy_template
    mapping: dict[str, Any]
    components: list[str] = field(default_factory=list)  # in merge order
    missing_components: list[str] = field(default_factory=list)


def resolve(
    name: str, kind: str, body: dict[str, Any], components: dict[str, dict[str, Any]]
) -> TemplateMapping:
    """The effective mapping of a template: its component templates in order, then its own mappings."""
    if kind == "legacy_template":
        return TemplateMapping(name, kind, unwrap(body.get("mappings")))
    merged: dict[str, Any] = {}
    used: list[str] = []
    missing: list[str] = []
    for component in body.get("composed_of") or []:
        spec = components.get(component)
        if spec is None:
            missing.append(component)  # allowed with ignore_missing_component_templates (e.g. logs@custom)
            continue
        used.append(component)
        merged = merge_mappings(merged, unwrap((spec.get("template") or {}).get("mappings")))
    merged = merge_mappings(merged, unwrap((body.get("template") or {}).get("mappings")))
    return TemplateMapping(name, kind, merged, used, missing)


def _wildcard(pattern: str, value: str) -> bool:
    """Elasticsearch's simple wildcard: only * is special."""
    return re.fullmatch(".*".join(re.escape(part) for part in pattern.split("*")), value) is not None


def _regex(pattern: str, value: str) -> bool:
    try:
        return re.fullmatch(pattern, value) is not None
    except re.error:
        return False


@dataclass(frozen=True)
class DynamicRule:
    """One entry of a mapping's dynamic_templates."""

    name: str
    match: tuple[str, ...] = ()
    unmatch: tuple[str, ...] = ()
    path_match: tuple[str, ...] = ()
    path_unmatch: tuple[str, ...] = ()
    mapping_types: tuple[str, ...] = ()
    unmatch_mapping_types: tuple[str, ...] = ()
    regex: bool = False
    target_type: str | None = None  # the type the rule maps matching fields to, when fixed

    def _name(self, pattern: str, name: str) -> bool:
        return _regex(pattern, name) if self.regex else _wildcard(pattern, name)

    def matches(self, path: str, field_type: str) -> bool:
        name = path.rsplit(".", 1)[-1]
        if self.match and not any(self._name(p, name) for p in self.match):
            return False
        if any(self._name(p, name) for p in self.unmatch):
            return False
        if self.path_match and not any(_wildcard(p, path) for p in self.path_match):
            return False
        if any(_wildcard(p, path) for p in self.path_unmatch):
            return False
        base = field_type.removeprefix("runtime:")
        json_type = JSON_TYPES.get(base)
        if self.mapping_types and "*" not in self.mapping_types:
            # The resulting type proves the rule applied even when the JSON type cannot be told (ip, geo...).
            if json_type not in self.mapping_types and self.target_type != base:
                return False
        return not (json_type and json_type in self.unmatch_mapping_types)


def dynamic_rules(mapping: dict[str, Any]) -> list[DynamicRule]:
    rules: list[DynamicRule] = []
    for entry in mapping.get("dynamic_templates") or []:
        if not isinstance(entry, dict) or len(entry) != 1:
            continue
        ((name, spec),) = entry.items()
        if not isinstance(spec, dict):
            continue

        def many(key: str, spec: dict[str, Any] = spec) -> tuple[str, ...]:
            value = spec.get(key)
            if isinstance(value, str):
                return (value,)
            return tuple(v for v in value if isinstance(v, str)) if isinstance(value, list) else ()

        target = (spec.get("mapping") or spec.get("runtime") or {}).get("type")
        rules.append(
            DynamicRule(
                name=name,
                match=many("match"),
                unmatch=many("unmatch"),
                path_match=many("path_match"),
                path_unmatch=many("path_unmatch"),
                mapping_types=many("match_mapping_type"),
                unmatch_mapping_types=many("unmatch_mapping_type"),
                regex=spec.get("match_pattern") == "regex",
                target_type=target if isinstance(target, str) and "{" not in target else None,
            )
        )
    return rules


def implicit_fields(index_mode: str | None, data_stream: bool) -> frozenset[str]:
    """Fields Elasticsearch adds by itself when a template leaves them out."""
    out: set[str] = set()
    if data_stream or index_mode in ("logsdb", "time_series"):
        out.add("@timestamp")
    if index_mode == "logsdb":
        out.update({"host", "host.name"})
    return frozenset(out)


@dataclass
class Comparison:
    """How an index's mapping compares with what its template defines."""

    origins: dict[str, str]  # path -> template | dynamic | elasticsearch | dynamic_template:<name>
    differs: list[dict[str, Any]]  # defined by the template, but typed or set up differently in the index
    missing: list[Field]  # defined by the template, absent from the index (the template changed later)

    def fields_by_origin(self, origin: str) -> list[str]:
        return [path for path, o in self.origins.items() if o == origin]

    def summary(self) -> dict[str, int]:
        dynamic_templates = sum(1 for o in self.origins.values() if o.startswith(DYNAMIC_TEMPLATE))
        return {
            "template": sum(1 for o in self.origins.values() if o == TEMPLATE),
            "dynamic": sum(1 for o in self.origins.values() if o == DYNAMIC),
            "dynamic_templates": dynamic_templates,
            "elasticsearch": sum(1 for o in self.origins.values() if o == ELASTICSEARCH),
            "differs": len(self.differs),
            "missing": len(self.missing),
        }


def compare(
    index_fields: list[Field], template_mapping: dict[str, Any], implicit: frozenset[str] = frozenset()
) -> Comparison:
    template_fields = flatten(template_mapping)
    defined = {f.path: f for f in template_fields}
    present = {f.path: f for f in index_fields}
    rules = dynamic_rules(template_mapping)
    origins: dict[str, str] = {}
    for path in sorted(present):  # a parent sorts before its children ("host" < "host.name")
        parent = path.rsplit(".", 1)[0] if "." in path else None
        if path in defined:
            origins[path] = TEMPLATE
        elif parent in origins and present[parent].type not in OBJECT_TYPES:
            origins[path] = origins[parent]  # a multi-field (name.keyword) comes with its parent
        elif path in implicit:
            origins[path] = ELASTICSEARCH
        else:
            rule = next((r for r in rules if r.matches(path, present[path].type)), None)
            origins[path] = f"{DYNAMIC_TEMPLATE}{rule.name}" if rule else DYNAMIC
    changes = diff_fields(template_fields, index_fields)
    differs = [
        {"path": new.path, "template": old.type, "index": new.type, "settings": {}}
        for old, new in changes.retyped
    ] + [
        {"path": new.path, "template": old.type, "index": new.type, "settings": setting_changes(old, new)}
        for old, new in changes.changed
    ]
    return Comparison(origins, sorted(differs, key=lambda d: d["path"]), changes.removed)
