"""Connecting to registered clusters, and the "Test connection" check."""

from typing import Any

from esm.config import Settings
from esm.crypto import SecretBox
from esm.db.models import Cluster
from esm.es import api
from esm.es.client import ClusterConnection, ESClient, ESError, ESUnavailable, TlsMode
from esm.i18n import t

MIN_SUPPORTED = (7, 5, 0)  # tested down to 7.5 (basic license, no security)
FULL_SINCE = (7, 15, 0)  # everything ES Manager reads


def secret_box(settings: Settings) -> SecretBox:
    return SecretBox.from_setting(settings.master_keys.get_secret_value() if settings.master_keys else None)


def credentials_payload(
    auth_type: str, username: str | None, password: str | None, api_key: str | None
) -> dict[str, Any]:
    if auth_type == "basic":
        return {"username": username or "", "password": password or ""}
    if auth_type == "api_key":
        return {"api_key": api_key or ""}
    return {}


def connection(
    hosts: list[str], tls_mode: str, ca_pem: str | None, credentials: dict[str, Any]
) -> ClusterConnection:
    mode: TlsMode = tls_mode if tls_mode in ("strict", "relaxed", "insecure") else "strict"  # type: ignore[assignment]
    return ClusterConnection(
        hosts=tuple(hosts),
        username=credentials.get("username") or None,
        password=credentials.get("password") or None,
        api_key=credentials.get("api_key") or None,
        ca_pem=ca_pem or None,
        tls_mode=mode,
    )


def cluster_connection(cluster: Cluster, box: SecretBox) -> ClusterConnection:
    creds = box.decrypt(cluster.credentials_enc) if cluster.credentials_enc else {}
    return connection(cluster.hosts, cluster.tls_mode, cluster.ca_pem, creds)


async def check_connection(conn: ClusterConnection, settings: Settings) -> dict[str, Any]:
    """Everything an admin needs to know before saving a cluster: reachable? which version, which
    account, which license, and which ES Manager features this account may use."""
    result: dict[str, Any] = {"ok": False, "warnings": []}
    warnings: list[str] = result["warnings"]
    async with ESClient(conn, ca_bundle=settings.ca_bundle) as es:
        try:
            info = await api.info(es)
        except ESUnavailable as exc:
            result["error"] = str(exc)
            return result
        except ESError as exc:
            result["error"] = (
                t("Wrong username/password or API key.")
                if exc.status == 401
                else f"{exc.status} {exc.error_type}: {exc.reason}"
            )
            return result

        version = info.get("version", {})
        result["host"] = es.last_host
        result["cluster"] = {
            "name": info.get("cluster_name"),
            "uuid": info.get("cluster_uuid"),
            "version": version.get("number"),
            "build_flavor": version.get("build_flavor"),
        }
        if version.get("distribution") == "opensearch":
            result["error"] = t(
                "This is OpenSearch, not Elasticsearch. ES Manager supports Elasticsearch only."
            )
            return result
        found = api.parse_version(version.get("number", ""))
        if found < MIN_SUPPORTED:
            warnings.append(
                t(
                    "Elasticsearch {value} is older than 7.5; some features may not work.",
                    value=version.get("number"),
                )
            )
        elif found < FULL_SINCE:
            warnings.append(
                t(
                    "Elasticsearch {value}: what this version does not have is left out (data streams and "
                    "index templates need 7.9, field usage 7.15, the programs that connect 7.13).",
                    value=version.get("number"),
                )
            )

        try:
            auth = await api.authenticate(es)
            roles = auth.get("roles", [])
            result["user"] = {
                "username": auth.get("username"),
                "roles": roles,
                "realm": (auth.get("authentication_realm") or {}).get("name"),
                "type": auth.get("authentication_type"),
            }
            if "superuser" in roles:
                warnings.append(
                    t(
                        "This account is a superuser. Use the read-only esm_monitor role instead "
                        "(see the setup guide)."
                    )
                )
        except ESError as exc:
            if api.security_off(exc):
                warnings.append(
                    t("Security is disabled on this cluster: anyone on the network can read and change it.")
                )

        try:
            lic = await api.license_info(es)
            result["license"] = {
                "type": lic.get("type"),
                "status": lic.get("status"),
                "expiry_date": lic.get("expiry_date"),
            }
        except ESError:
            result["license"] = None

        gates = api.Gates(api.parse_version(version.get("number", "")))
        result["capabilities"] = api.capabilities_out(await api.probe_capabilities(es, gates))
        if conn.tls_mode == "insecure":
            warnings.append(
                t("TLS verification is off: the connection could be intercepted. Upload the CA certificate.")
            )
        if any(h.startswith("http://") for h in conn.hosts):
            warnings.append(t("Plain HTTP: credentials travel unencrypted."))
        result["ok"] = True
    return result
