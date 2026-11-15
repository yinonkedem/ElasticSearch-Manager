"""Real Elasticsearch answers captured from the dev clusters by scripts/capture_fixtures.py."""

import json
from functools import cache
from pathlib import Path
from typing import Any

ES_FIXTURES = Path(__file__).parent / "es"


@cache
def es_fixture(cluster: str, call: str) -> Any:
    """es_fixture("prod-a", "cat_indices") -> parsed JSON for that cluster (any captured version)."""
    folder = next(ES_FIXTURES.glob(f"{cluster}-*"))
    return json.loads((folder / f"{call}.json").read_text())
