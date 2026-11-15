import ssl
from pathlib import Path

import httpx
import pytest
import respx

from esm.es.api import batches, parse_version
from esm.es.client import ClusterConnection, ESClient, ESError, ESUnavailable, build_ssl_context, quote_names

CA_PEM = Path(__file__).parents[3] / "deploy" / "compose" / ".dev" / "certs" / "ca" / "ca.crt"
HOSTS = ("https://es-01:9200", "https://es-02:9200")


@respx.mock
async def test_fails_over_to_the_next_node() -> None:
    respx.get("https://es-01:9200/").mock(side_effect=httpx.ConnectError("Connection refused"))
    respx.get("https://es-02:9200/").mock(return_value=httpx.Response(200, json={"cluster_name": "prod-a"}))
    async with ESClient(ClusterConnection(hosts=HOSTS, tls_mode="insecure")) as es:
        assert (await es.get("/"))["cluster_name"] == "prod-a"
        assert es.last_host == "https://es-02:9200"


@respx.mock
async def test_all_nodes_down_explains_each_one() -> None:
    respx.get("https://es-01:9200/").mock(side_effect=httpx.ConnectError("Connection refused"))
    respx.get("https://es-02:9200/").mock(side_effect=httpx.ConnectTimeout("timed out"))
    async with ESClient(ClusterConnection(hosts=HOSTS, tls_mode="insecure")) as es:
        with pytest.raises(ESUnavailable) as caught:
            await es.get("/")
    message = str(caught.value)
    assert "es-01:9200: connection refused" in message
    assert "es-02:9200: connection timed out" in message


@respx.mock
async def test_error_answers_are_parsed() -> None:
    body = {
        "error": {
            "root_cause": [{"type": "security_exception", "reason": "action denied"}],
            "type": "security_exception",
            "reason": "action denied",
        },
        "status": 403,
    }
    respx.get("https://es-01:9200/_security/user").mock(return_value=httpx.Response(403, json=body))
    async with ESClient(ClusterConnection(hosts=HOSTS[:1], tls_mode="insecure")) as es:
        with pytest.raises(ESError) as caught:
            await es.get("/_security/user")
    assert (caught.value.status, caught.value.error_type) == (403, "security_exception")


@respx.mock
async def test_credentials_and_tracking_headers() -> None:
    route = respx.get("https://es-01:9200/").mock(return_value=httpx.Response(200, json={}))
    async with ESClient(ClusterConnection(hosts=HOSTS[:1], api_key="aWQ6a2V5", tls_mode="insecure")) as es:
        await es.get("/")
    sent = route.calls.last.request
    assert sent.headers["authorization"] == "ApiKey aWQ6a2V5"
    assert sent.headers["x-opaque-id"] == "es-manager"

    route.reset()
    async with ESClient(
        ClusterConnection(hosts=HOSTS[:1], username="esm-monitor", password="pw", tls_mode="insecure")
    ) as es:
        await es.get("/")
    assert route.calls.last.request.headers["authorization"].startswith("Basic ")


@respx.mock
async def test_booleans_become_lowercase_query_values() -> None:
    route = respx.get("https://es-01:9200/_ilm/explain").mock(return_value=httpx.Response(200, json={}))
    async with ESClient(ClusterConnection(hosts=HOSTS[:1], tls_mode="insecure")) as es:
        await es.get("/_ilm/explain", only_managed=True, skip=None)
    assert route.calls.last.request.url.query == b"only_managed=true"


def test_tls_modes() -> None:
    strict = build_ssl_context(None, "strict", None)
    relaxed = build_ssl_context(None, "relaxed", None)
    assert isinstance(strict, ssl.SSLContext) and strict.verify_flags & ssl.VERIFY_X509_STRICT
    assert isinstance(relaxed, ssl.SSLContext) and not relaxed.verify_flags & ssl.VERIFY_X509_STRICT
    assert relaxed.check_hostname and relaxed.verify_mode == ssl.CERT_REQUIRED
    assert build_ssl_context(None, "insecure", None) is False


@pytest.mark.skipif(not CA_PEM.exists(), reason="dev CA not created (make dev-certs)")
def test_cluster_ca_is_trusted() -> None:
    context = build_ssl_context(CA_PEM.read_text(), "strict", None)
    assert isinstance(context, ssl.SSLContext)
    assert any(c["subject"] == ((("commonName", "ES Manager Dev CA"),),) for c in context.get_ca_certs())


def test_index_names_in_urls() -> None:
    assert quote_names(["logs+2026", "a,b"]) == "logs%2B2026,a%2Cb"
    names = [f"index-{i:04d}" for i in range(1000)]
    parts = batches(names, max_url_chars=300)
    assert sum(len(p) for p in parts) == 1000
    assert all(len(",".join(p)) <= 300 for p in parts)


def test_versions() -> None:
    assert parse_version("9.5.6") == (9, 5, 6)
    assert parse_version("8.19.25-SNAPSHOT") == (8, 19, 25)
    assert parse_version("garbage") == (0, 0, 0)
