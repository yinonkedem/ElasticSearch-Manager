"""Mappings: canonical form and content hash, a flat field list, field-level diffs and type conflicts."""

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from esm.i18n import Join, Msg, T, items

# Field parameters worth showing and comparing (the rest is noise for a catalog).
NOTABLE_PARAMS = (
    "index",
    "doc_values",
    "store",
    "enabled",
    "dynamic",
    "analyzer",
    "search_analyzer",
    "normalizer",
    "ignore_above",
    "format",
    "null_value",
    "coerce",
    "copy_to",
    "scaling_factor",
    "dims",
    "similarity",
    "time_series_dimension",
    "time_series_metric",
    "path",
)
OBJECT_TYPES = frozenset({"object", "nested", "flattened"})


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def mapping_hash(mapping: dict[str, Any]) -> str:
    """Identical mappings (e.g. on every daily index of a family) get the same hash and are stored once."""
    return hashlib.sha256(canonical_json(mapping).encode()).hexdigest()


@dataclass(frozen=True)
class Field:
    path: str
    type: str
    params: dict[str, Any] = field(default_factory=dict, compare=False, hash=False)

    @property
    def is_leaf(self) -> bool:
        return self.type not in OBJECT_TYPES or self.type == "flattened"


def flatten(mapping: dict[str, Any]) -> list[Field]:
    """Every field, including object/nested fields, multi-fields ("name.keyword") and runtime fields."""
    out: list[Field] = []

    def walk(properties: dict[str, Any], prefix: str) -> None:
        for name in sorted(properties):
            spec = properties[name]
            path = f"{prefix}{name}"
            ftype = spec.get("type") or "object"
            out.append(Field(path, ftype, {k: spec[k] for k in NOTABLE_PARAMS if k in spec}))
            if "properties" in spec:
                walk(spec["properties"], f"{path}.")
            for sub in sorted(spec.get("fields") or {}):
                subspec = spec["fields"][sub]
                out.append(
                    Field(
                        f"{path}.{sub}",
                        subspec.get("type", "keyword"),
                        {k: subspec[k] for k in NOTABLE_PARAMS if k in subspec},
                    )
                )

    walk(mapping.get("properties") or {}, "")
    for name in sorted(mapping.get("runtime") or {}):
        out.append(Field(name, f"runtime:{mapping['runtime'][name].get('type', 'keyword')}"))
    return out


def field_count(mapping: dict[str, Any]) -> int:
    """Roughly what index.mapping.total_fields.limit counts: fields, objects, multi-fields, runtime."""
    return len(flatten(mapping))


def setting_changes(old: Field, new: Field) -> dict[str, dict[str, Any]]:
    """Field settings (ignore_above, index, analyzer...) that differ: {setting: {"from": a, "to": b}}."""
    keys = sorted(set(old.params) | set(new.params))
    return {
        k: {"from": old.params.get(k), "to": new.params.get(k)}
        for k in keys
        if old.params.get(k) != new.params.get(k)
    }


@dataclass
class MappingDiff:
    added: list[Field] = field(default_factory=list)
    removed: list[Field] = field(default_factory=list)
    retyped: list[tuple[Field, Field]] = field(default_factory=list)
    changed: list[tuple[Field, Field]] = field(default_factory=list)  # same type, other settings

    @property
    def empty(self) -> bool:
        return not (self.added or self.removed or self.retyped or self.changed)

    def summary_msg(self, limit: int = 5) -> Msg | Join:
        """What changed, in the reader's language (kept with change events)."""

        def names(fields: list[Field]) -> Msg | str:
            return items([f.path for f in fields], limit)

        parts: list[Msg | Join | str] = []
        if self.added:
            parts.append(
                T("{count} field(s) added: {fields}", count=len(self.added), fields=names(self.added))
            )
        if self.removed:
            parts.append(
                T("{count} field(s) removed: {fields}", count=len(self.removed), fields=names(self.removed))
            )
        if self.retyped:
            changes = ", ".join(f"{old.path} {old.type}→{new.type}" for old, new in self.retyped[:limit])
            parts.append(T("{count} type change(s): {changes}", count=len(self.retyped), changes=changes))
        if self.changed:
            parts.append(
                T(
                    "{count} field(s) with other settings: {fields}",
                    count=len(self.changed),
                    fields=names([n for _, n in self.changed]),
                )
            )
        return Join("; ", parts) if parts else T("no field changes")

    def summary(self, limit: int = 5) -> str:
        return self.summary_msg(limit).render()

    def as_dict(self) -> dict[str, Any]:
        return {
            "added": [{"path": f.path, "type": f.type} for f in self.added],
            "removed": [{"path": f.path, "type": f.type} for f in self.removed],
            "retyped": [{"path": o.path, "from": o.type, "to": n.type} for o, n in self.retyped],
            "changed": [
                {"path": n.path, "type": n.type, "settings": setting_changes(o, n)} for o, n in self.changed
            ],
        }


def diff(old: dict[str, Any] | None, new: dict[str, Any]) -> MappingDiff:
    return diff_fields(flatten(old or {}), flatten(new))


def diff_fields(old: list[Field], new: list[Field]) -> MappingDiff:
    before = {f.path: f for f in old}
    after = {f.path: f for f in new}
    result = MappingDiff()
    for path in sorted(after.keys() - before.keys()):
        result.added.append(after[path])
    for path in sorted(before.keys() - after.keys()):
        result.removed.append(before[path])
    for path in sorted(before.keys() & after.keys()):
        if before[path].type != after[path].type:
            result.retyped.append((before[path], after[path]))
        elif before[path].params != after[path].params:
            result.changed.append((before[path], after[path]))
    return result


def type_conflicts(mappings: dict[str, dict[str, Any]]) -> dict[str, dict[str, list[str]]]:
    """Fields that have different types in different indices: {path: {type: [index, ...]}}.

    Such fields break searches and Kibana data views across an index pattern.
    """
    seen: dict[str, dict[str, list[str]]] = {}
    for index, mapping in sorted(mappings.items()):
        for f in flatten(mapping):
            if f.is_leaf:
                seen.setdefault(f.path, {}).setdefault(f.type, []).append(index)
    return {path: types for path, types in seen.items() if len(types) > 1}
