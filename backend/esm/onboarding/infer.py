"""A first mapping from one sample document: types from the values, usage from the names.

Every guess is shown to the team (and the DBA) to correct before anything is created.
"""

import ipaddress
import json
import re
from typing import Any

from esm.onboarding.form import FieldSpec, FieldType, FieldUse, UseCase

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$")
FREE_TEXT = frozenset(
    {"message", "description", "body", "text", "title", "summary", "comment", "content", "error"}
)
ID_LIKE = re.compile(r"(^|[._])(id|uuid|guid|key|code|sku|hash|token|ref)$|_id$|Id$")
MAX_DEPTH = 8


def sample_size(sample: dict[str, Any]) -> int:
    """Bytes of the document as JSON: what one document costs before Elasticsearch stores it."""
    return len(json.dumps(sample, separators=(",", ":")).encode())


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def _string(path: str, value: str, use_case: UseCase) -> tuple[FieldType, FieldUse]:
    name = path.rsplit(".", 1)[-1].lower()
    if DATE.match(value):
        return "date", "filter"
    if _is_ip(value):
        return "ip", "filter"
    if name in FREE_TEXT or (len(value) > 120 and " " in value) or len(value.split()) > 6:
        if use_case in ("logs", "events", "traces") and name == "message":
            return "match_only_text", "search"  # log lines: searchable, without scoring data
        return "text", "search"
    return "keyword", "filter"


def _geo(value: dict[str, Any]) -> bool:
    keys = set(value)
    return keys in ({"lat", "lon"}, {"lat", "lng"}) and all(isinstance(value[k], int | float) for k in keys)


def infer(sample: dict[str, Any], use_case: UseCase = "logs") -> list[FieldSpec]:
    """Fields of the sample, parents before children."""
    out: list[FieldSpec] = []

    def walk(value: Any, path: str, depth: int) -> None:
        if isinstance(value, list):
            items = [v for v in value if v is not None]
            numbers = [v for v in items if isinstance(v, int | float) and not isinstance(v, bool)]
            if items and len(numbers) == len(items) and (use_case == "vector" or len(numbers) >= 32):
                out.append(FieldSpec(path=path, type="dense_vector", use="search", dims=len(numbers)))
                return
            if items:
                walk(items[0], path, depth)  # Elasticsearch fields hold one value or many alike
            return
        if isinstance(value, dict):
            if _geo(value):
                out.append(FieldSpec(path=path, type="geo_point", use="filter"))
                return
            if depth >= MAX_DEPTH:
                out.append(FieldSpec(path=path, type="flattened", use="filter"))
                return
            if path:
                out.append(FieldSpec(path=path, type="object", use="filter"))
            for key, child in value.items():
                if isinstance(key, str) and key and not key.startswith("_"):
                    walk(child, f"{path}.{key}" if path else key, depth + 1)
            return
        if isinstance(value, bool):
            out.append(FieldSpec(path=path, type="boolean", use="filter"))
        elif isinstance(value, int):
            out.append(FieldSpec(path=path, type="keyword" if ID_LIKE.search(path) else "long", use="filter"))
        elif isinstance(value, float):
            out.append(FieldSpec(path=path, type="double", use="filter"))
        elif isinstance(value, str):
            ftype, use = _string(path, value, use_case)
            if ftype == "keyword" and use_case == "metrics" and not ID_LIKE.search(path):
                out.append(FieldSpec(path=path, type=ftype, use=use, dimension=True))  # labels of a series
            else:
                out.append(FieldSpec(path=path, type=ftype, use=use))
        # null: no type can be told; the team adds it by hand

    walk(sample, "", 0)
    return [f for f in out if re.fullmatch(r"[A-Za-z0-9_@][A-Za-z0-9_@.\-]{0,199}", f.path)]
