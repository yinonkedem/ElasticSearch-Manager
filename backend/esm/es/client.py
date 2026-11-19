"""Async REST client for one Elasticsearch cluster.

Plain JSON over httpx (no version-pinned client library), so 7.17, 8.x and 9.x clusters all work.
A cluster is several node URLs (typically its Linux servers); requests fail over between them.
"""

import re
import ssl
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

import httpx

from esm import __version__
from esm.i18n import t

TlsMode = Literal["strict", "relaxed", "insecure"]

# How long a host that refused or timed out a connection is skipped.
HOST_COOLDOWN_SECONDS = 30.0


@dataclass(frozen=True)
class ClusterConnection:
    hosts: tuple[str, ...]  # e.g. ("https://es-prod-a-01.example.local:9200", ...)
    username: str | None = None
    password: str | None = None
    api_key: str | None = None  # the "encoded" form returned by Elasticsearch: base64(id:key)
    ca_pem: str | None = None
    tls_mode: TlsMode = "strict"
    connect_timeout: float = 5.0
    read_timeout: float = 30.0


class ESError(Exception):
    """Elasticsearch answered, with an error status."""

    def __init__(self, status: int, error_type: str, reason: str, body: Any = None) -> None:
        super().__init__(f"HTTP {status} {error_type}: {reason}")
        self.status = status
        self.error_type = error_type
        self.reason = reason
        self.body = body


class ESUnavailable(Exception):
    """No host of the cluster could be reached (connection, TLS or timeout problems)."""


def build_ssl_context(ca_pem: str | None, tls_mode: TlsMode, ca_bundle: Path | None) -> ssl.SSLContext | bool:
    """Trust the cluster's own CA if given, else the organization bundle, else the system store.

    strict   - full verification, including Python's strict X.509 checks (the default).
    relaxed  - full chain and hostname verification, without the strict X.509 checks that reject
               certificates from older internal CAs (e.g. a missing Authority Key Identifier).
    insecure - no verification at all. Only for a first test; the UI marks such clusters in red.
    """
    if tls_mode == "insecure":
        return False
    if ca_pem:
        context = ssl.create_default_context(cadata=ca_pem)
    elif ca_bundle:
        context = ssl.create_default_context(cafile=str(ca_bundle))
    else:
        context = ssl.create_default_context()
    if tls_mode == "relaxed":
        context.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return context


def quote_names(names: list[str] | tuple[str, ...]) -> str:
    """Comma-joined index names for a URL path ('+' must be encoded for Elasticsearch)."""
    return ",".join(quote(name, safe="") for name in names)


def describe_connection_error(exc: Exception) -> str:
    text = str(exc) or type(exc).__name__
    if "CERTIFICATE_VERIFY_FAILED" in text or "certificate verify failed" in text:
        hint = (
            t("upload the cluster's CA certificate")
            if "unable to get local issuer" in text or "self-signed" in text
            else t("if the CA is an older internal CA, try TLS mode 'relaxed'")
            if "Authority Key Identifier" in text or "Basic Constraints" in text
            else ""
        )
        match = re.search(r"certificate verify failed: ([^(]+)", text)
        reason = match[1].strip() if match else t("verification failed")
        if hint:
            return t("TLS certificate not trusted ({reason}) - {hint}", reason=reason, hint=hint)
        return t("TLS certificate not trusted ({reason})", reason=reason)
    if isinstance(exc, httpx.ConnectTimeout):
        return t("connection timed out (firewall or wrong address?)")
    if isinstance(exc, httpx.ReadTimeout):
        return t("no answer in time (cluster overloaded?)")
    if "Name or service not known" in text or "nodename nor servname" in text:
        return t("host name not found (DNS)")
    if "Connection refused" in text:
        return t("connection refused (wrong port, or Elasticsearch is down)")
    return text


class ESClient:
    def __init__(self, conn: ClusterConnection, *, ca_bundle: Path | None = None) -> None:
        if not conn.hosts:
            raise ValueError("a cluster needs at least one host")
        headers = {
            "Accept": "application/json",
            "User-Agent": f"es-manager/{__version__}",
            # Shows up in Elasticsearch audit logs, slow logs and the tasks API.
            "X-Opaque-Id": "es-manager",
        }
        auth: httpx.Auth | None = None
        if conn.api_key:
            headers["Authorization"] = f"ApiKey {conn.api_key}"
        elif conn.username:
            auth = httpx.BasicAuth(conn.username, conn.password or "")
        self.conn = conn
        self._http = httpx.AsyncClient(
            verify=build_ssl_context(conn.ca_pem, conn.tls_mode, ca_bundle),
            auth=auth,
            headers=headers,
            timeout=httpx.Timeout(conn.read_timeout, connect=conn.connect_timeout),
            follow_redirects=False,
        )
        self._hosts = [h.rstrip("/") for h in conn.hosts]
        self._next = 0
        self._down_until: dict[str, float] = {}
        self.last_host: str | None = None

    async def aclose(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> "ESClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    def _host_order(self) -> list[str]:
        """Round-robin start, healthy hosts first, hosts in cooldown last (never skipped entirely)."""
        start = self._next % len(self._hosts)
        self._next += 1
        ordered = self._hosts[start:] + self._hosts[:start]
        now = time.monotonic()
        return [h for h in ordered if self._down_until.get(h, 0) <= now] + [
            h for h in ordered if self._down_until.get(h, 0) > now
        ]

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        content: str | None = None,
        content_type: str | None = None,
    ) -> Any:
        errors: list[str] = []
        headers = {"Content-Type": content_type} if content_type else None
        for host in self._host_order():
            try:
                response = await self._http.request(
                    method, host + path, params=params, json=json, content=content, headers=headers
                )
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                # The node is unreachable: try the next one.
                self._down_until[host] = time.monotonic() + HOST_COOLDOWN_SECONDS
                errors.append(f"{host}: {describe_connection_error(exc)}")
                continue
            except httpx.TransportError as exc:
                # The node accepted the request but failed while answering: do not repeat it elsewhere.
                raise ESUnavailable(f"{host}: {describe_connection_error(exc)}") from exc
            self.last_host = host
            return _parse(response)
        raise ESUnavailable("; ".join(errors))

    async def get(self, path: str, **params: Any) -> Any:
        return await self.request("GET", path, params=_clean(params))

    async def post(self, path: str, json: Any = None, **params: Any) -> Any:
        return await self.request("POST", path, params=_clean(params), json=json)

    async def put(self, path: str, json: Any = None, **params: Any) -> Any:
        return await self.request("PUT", path, params=_clean(params), json=json)

    async def exists(self, path: str) -> bool:
        try:
            await self.request("HEAD", path)
        except ESError as exc:
            if exc.status == 404:
                return False
            raise
        return True


def _clean(params: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in params.items():
        if value is None:
            continue
        out[key] = ("true" if value else "false") if isinstance(value, bool) else value
    return out


def _parse(response: httpx.Response) -> Any:
    body: Any = None
    if response.content:
        try:
            body = response.json()
        except ValueError:
            body = response.text
    if response.status_code < 400:
        return body
    error_type, reason = "http_error", response.reason_phrase or ""
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            root = (err.get("root_cause") or [err])[0]
            error_type = str(root.get("type") or err.get("type") or error_type)
            reason = str(root.get("reason") or err.get("reason") or reason)
        elif isinstance(err, str):
            reason = err
    raise ESError(response.status_code, error_type, reason, body)
