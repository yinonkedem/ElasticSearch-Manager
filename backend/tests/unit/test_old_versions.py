"""Elasticsearch 7.5 with a basic license and no security: collection asks only for what that version has,
and says "security is off" instead of failing. (The same was checked on a real 7.5.2: make dev-legacy.)"""

from typing import Any

import pytest

from esm.collect import jobs
from esm.es import api
from esm.es.client import ESError

SECURITY_OFF = (
    "Security must be explicitly enabled when using a [basic] license. Enable security by setting "
    "[xpack.security.enabled] to [true] in the elasticsearch.yml file and restart the node."
)
# What 7.5 does not have, and how it answers.
MISSING = ("/_data_stream", "/_index_template", "/_component_template", "/_resolve", "/_ml/trained_models")


class Old75:
    """Answers like Elasticsearch 7.5.2 without security, and records every request."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, Any]]] = []

    async def get(self, path: str, **params: Any) -> Any:
        return self._answer(path, params)

    async def post(self, path: str, json: Any = None, **params: Any) -> Any:
        return self._answer(path, params)

    def _answer(self, path: str, params: dict[str, Any]) -> Any:
        self.asked.append((path, params))
        if path.startswith("/_security"):
            raise ESError(500, "exception", SECURITY_OFF)
        if path.startswith(MISSING):
            raise ESError(400, "invalid_index_name_exception", f"Invalid index name [{path}]")
        if path.startswith("/_cat/") and "expand_wildcards" in params:
            raise ESError(
                400, "illegal_argument_exception", "contains unrecognized parameter: [expand_wildcards]"
            )
        if "hidden" in str(params.get("expand_wildcards", "")):
            raise ESError(400, "illegal_argument_exception", "No valid expand wildcard value [hidden]")
        if path == "/":
            return {"version": {"number": "7.5.2"}, "cluster_name": "legacy"}
        if path.startswith("/_cat/"):
            return []
        return {}


@pytest.fixture
def ctx() -> jobs.JobContext:
    return jobs.JobContext(gates=api.Gates((7, 5, 2)))


async def test_every_scan_reads_only_what_7_5_has(ctx: jobs.JobContext) -> None:
    es = Old75()
    ctx.usage_indices = ["orders"]
    for job in jobs.JOBS:
        item = await job.run(es, ctx)  # type: ignore[arg-type]  # raises if it asks for anything 7.5 lacks
        if job.name == "identity":  # as collection does: what the account may read, before the rest
            ctx.capabilities = item["capabilities"]
    asked = [path for path, _ in es.asked]
    assert not any(path.startswith(MISSING) for path in asked)
    assert not any("_field_usage_stats" in path for path in asked)  # 7.15
    assert "/_nodes/stats/http" not in asked  # 7.13


async def test_without_security_the_portal_says_so() -> None:
    capabilities = await api.probe_capabilities(Old75(), api.Gates((7, 5, 2)))  # type: ignore[arg-type]
    assert capabilities["security"]["ok"] is False
    assert capabilities["security"]["reason"] == "security is off on this cluster"
    assert all(capabilities[key]["ok"] for key in ("health", "indices", "templates", "ilm", "snapshots"))
    assert capabilities["documents"]["ok"]  # no security: everything may be read
    # The security scan then reads nothing, instead of failing.
    ctx = jobs.JobContext(gates=api.Gates((7, 5, 2)), capabilities=capabilities)
    assert (await jobs.security(Old75(), ctx))["kinds"] == {}  # type: ignore[arg-type]


async def test_an_unknown_version_reads_everything() -> None:
    gates = api.Gates((0, 0, 0))
    assert gates.data_streams and gates.hidden_indices and gates.field_usage and gates.composable_templates
