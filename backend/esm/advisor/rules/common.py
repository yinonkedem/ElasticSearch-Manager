"""Small helpers the rules share: sizes and durations in words, lists, and the newest index of a pattern."""

import json
import re
from datetime import datetime
from typing import Any

from esm.db.models import EsIndex

GB = 1024**3
DURATION = re.compile(r"^(\d+)(ms|s|m|h|d)$")
SECONDS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400}
LISTED = 5


def size(value: float | int | None) -> str:
    if value is None:
        return "?"
    amount = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(amount) < 1024 or unit == "TB":
            return f"{amount:.0f} {unit}" if unit == "B" or amount >= 100 else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TB"


def listing(names: list[str], limit: int = LISTED) -> str:
    shown = ", ".join(names[:limit])
    return f"{shown} and {len(names) - limit} more" if len(names) > limit else shown


def seconds(text: str | None) -> float | None:
    """ "7d" -> 604800 (Elasticsearch time units)."""
    match = DURATION.match(str(text or "").strip())
    return int(match[1]) * SECONDS[match[2]] if match else None


def days(value: float) -> str:
    return f"{value:.0f} day{'s' if round(value) != 1 else ''}"


def age_days(when: datetime | None, now: datetime) -> float | None:
    return (now - when).total_seconds() / 86400 if when else None


def newest(indices: list[EsIndex]) -> EsIndex | None:
    dated = [i for i in indices if i.created_at_es]
    return max(dated, key=lambda i: i.created_at_es) if dated else None  # type: ignore[arg-type, return-value]


def body(value: Any) -> str:
    return json.dumps(value, indent=2)


def request(method: str, path: str, payload: Any | None = None) -> str:
    """One Kibana Dev Tools request."""
    return f"{method} {path}" + (f"\n{body(payload)}" if payload is not None else "")


def requests(*parts: str) -> str:
    return "\n\n".join(parts)
