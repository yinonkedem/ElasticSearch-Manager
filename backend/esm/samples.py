"""The sample document viewer: a few documents of one index, read live for an admin and never stored.

Values of fields whose names look sensitive are hidden before the documents leave the portal.
"""

from typing import Any

# Field-name fragments (lowercase) whose values are always hidden.
SENSITIVE = (
    "password",
    "passwd",
    "secret",
    "token",
    "apikey",
    "api_key",
    "authorization",
    "cookie",
    "credit_card",
    "creditcard",
    "card_number",
    "cardnumber",
    "cvv",
    "ssn",
    "iban",
    "private_key",
    "privatekey",
)
HIDDEN = "•••• hidden"
MAX_DOCUMENTS = 20
# Random samples score only the first documents of each shard, so big indices stay cheap to sample.
RANDOM_SCAN_PER_SHARD = 10_000


def sensitive_names(extra: str = "") -> tuple[str, ...]:
    return SENSITIVE + tuple(part.strip().lower() for part in extra.split(",") if part.strip())


def redact(value: Any, names: tuple[str, ...]) -> tuple[Any, int]:
    """A copy with the values of sensitive-looking fields hidden (whole objects too), and how many."""
    hidden = 0

    def walk(item: Any) -> Any:
        nonlocal hidden
        if isinstance(item, dict):
            out: dict[str, Any] = {}
            for key, child in item.items():
                if any(name in str(key).lower() for name in names):
                    out[key] = HIDDEN
                    hidden += 1
                else:
                    out[key] = walk(child)
            return out
        if isinstance(item, list):
            return [walk(child) for child in item]
        return item

    return walk(value), hidden


def search_body(size: int, order: str, query: str | None, time_field: str | None) -> dict[str, Any]:
    """Newest first (when the index has a time field) or random, optionally filtered (Lucene syntax)."""
    match: dict[str, Any] = (
        {"query_string": {"query": query, "lenient": True}} if query and query.strip() else {"match_all": {}}
    )
    body: dict[str, Any] = {"size": min(size, MAX_DOCUMENTS), "track_total_hits": False, "timeout": "10s"}
    if order == "random":
        body["query"] = {"function_score": {"query": match, "random_score": {}, "boost_mode": "replace"}}
        body["terminate_after"] = RANDOM_SCAN_PER_SHARD
    else:
        body["query"] = match
        if time_field:
            body["sort"] = [{time_field: {"order": "desc", "unmapped_type": "date"}}]
    return body
