"""Sign-in with Active Directory (or another LDAP directory) over LDAPS.

A read-only service account finds the user; the user's own password is checked by binding as the user;
then the user's groups decide their portal roles (admin-configured group -> role mappings) and their
projects (each project lists its groups). Nothing is written to the directory.

ldap3 is synchronous: callers run these functions in a worker thread.
"""

import re
import ssl
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from ldap3 import FIRST, NONE, SIMPLE, SUBTREE, Connection, Server, ServerPool, Tls
from ldap3.core.exceptions import LDAPException
from ldap3.utils.conv import escape_filter_chars
from ldap3.utils.dn import parse_dn
from pydantic import BaseModel, Field, field_validator

from esm.es.client import build_ssl_context
from esm.i18n import t

GroupMode = Literal["nested", "member_of", "filter"]
# AD's LDAP_MATCHING_RULE_IN_CHAIN: groups the user is in directly or through other groups.
NESTED_GROUPS = "(&(objectClass=group)(member:1.2.840.113556.1.4.1941:={user_dn}))"
AD_USER_FILTER = "(&(objectCategory=person)(objectClass=user)(sAMAccountName={username}))"


class RoleMapping(BaseModel):
    group: str = Field(min_length=1, max_length=512)  # a group's DN, or its name (CN)
    role: Literal["admin", "viewer", "developer"]


class DirectorySettings(BaseModel):
    """How to reach the directory and read users and groups (stored in app_settings, password encrypted)."""

    enabled: bool = False
    urls: list[str] = Field(
        default_factory=list, max_length=10
    )  # ldaps://dc01.example.local:636, tried in order
    bind_dn: str = Field(default="", max_length=512)  # the service account (DN or user@domain)
    user_base: str = Field(default="", max_length=512)  # e.g. DC=example,DC=local
    user_filter: str = Field(default=AD_USER_FILTER, max_length=1000)
    username_attribute: str = Field(default="sAMAccountName", max_length=64)
    display_name_attribute: str = Field(default="displayName", max_length=64)
    email_attribute: str = Field(default="mail", max_length=64)
    group_mode: GroupMode = "nested"
    group_base: str | None = Field(default=None, max_length=512)  # default: user_base
    group_filter: str = Field(default="(&(objectClass=groupOfNames)(member={user_dn}))", max_length=1000)
    ca_pem: str | None = Field(default=None, max_length=200_000)  # else the organization CA bundle
    tls_mode: Literal["strict", "relaxed"] = "strict"
    timeout: int = Field(default=10, ge=2, le=60)
    role_mappings: list[RoleMapping] = Field(default_factory=list, max_length=200)

    @field_validator("urls")
    @classmethod
    def _ldaps_only(cls, urls: list[str]) -> list[str]:
        cleaned = [u.strip().rstrip("/") for u in urls if u.strip()]
        for url in cleaned:
            parsed = urlparse(url)
            if parsed.scheme != "ldaps" or not parsed.hostname:
                raise ValueError(
                    t("{url}: use ldaps://host:636 (credentials must travel encrypted)", url=url)
                )
        return cleaned

    @field_validator("user_filter")
    @classmethod
    def _has_username(cls, value: str) -> str:
        if "{username}" not in value:
            raise ValueError(t("The user filter must contain {username}"))
        return value


@dataclass
class DirectoryUser:
    dn: str
    username: str
    display_name: str | None
    email: str | None
    groups: list[tuple[str, str]] = field(default_factory=list)  # (dn, name)


class DirectoryError(Exception):
    """The directory could not be used (unreachable, TLS, service account): not the user's fault."""


def describe(exc: Exception) -> str:
    """A readable reason for an LDAP connection failure."""
    text = str(exc)
    if "certificate verify failed" in text or "CERTIFICATE_VERIFY_FAILED" in text:
        match = re.search(r"certificate verify failed: (.+?)\s*\(_ssl", text)
        reason = match[1].replace("\\", "").strip(" .") if match else "not trusted"
        if "match" in reason.lower():
            return t(
                "The domain controller's certificate is not for this address ({reason}): use the name in it",
                reason=reason,
            )
        hint = (
            t("if your internal CA is an older one, try certificate checking 'Relaxed'")
            if "Authority Key Identifier" in reason or "Basic Constraints" in reason
            else t("load the CA certificate that signed the domain controllers' certificates")
        )
        return t(
            "The domain controller's certificate is not trusted ({reason}): {hint}", reason=reason, hint=hint
        )
    if "no active server available" in text:
        return t("No domain controller answered: check the ldaps:// addresses, port 636 and the firewall")
    return t("The directory could not be used: {text}", text=text[:300])


class _Tls(Tls):  # type: ignore[misc]
    """ldap3 TLS with the portal's SSL context: its CA handling, strict or relaxed checks, and the host name
    verified by Python (ldap3's own context turns host name checking off)."""

    def __init__(self, context: ssl.SSLContext) -> None:
        super().__init__(validate=ssl.CERT_REQUIRED)
        self._context = context

    def wrap_socket(self, connection: Any, do_handshake: bool = False) -> None:
        connection.socket = self._context.wrap_socket(
            connection.socket,
            server_side=False,
            do_handshake_on_connect=do_handshake,
            server_hostname=connection.server.host,
        )


Connect = Callable[[str, str], Connection]


def connector(settings: DirectorySettings, ca_bundle: Path | None) -> Connect:
    """A function that opens a connection bound as (user, password), trying each URL in order."""
    context = build_ssl_context(settings.ca_pem, settings.tls_mode, ca_bundle)
    assert isinstance(context, ssl.SSLContext)  # strict or relaxed: always verified
    servers = []
    for url in settings.urls:
        parsed = urlparse(url)
        servers.append(
            Server(
                parsed.hostname,
                port=parsed.port or 636,
                use_ssl=True,
                tls=_Tls(context),
                get_info=NONE,
                connect_timeout=settings.timeout,
            )
        )
    pool = ServerPool(servers, pool_strategy=FIRST, active=1, exhaust=False)

    def connect(user: str, password: str) -> Connection:
        return Connection(
            pool,
            user=user,
            password=password,
            authentication=SIMPLE,
            read_only=True,
            receive_timeout=settings.timeout,
            raise_exceptions=False,
        )

    return connect


def _first(entry: Any, attribute: str) -> str | None:
    values = entry.get("attributes", {}).get(attribute)
    if isinstance(values, list):
        values = values[0] if values else None
    return str(values) if values not in (None, "") else None


def group_name(dn: str) -> str:
    """The first RDN's value: CN=ES-DBA,OU=Groups,DC=example,DC=local -> ES-DBA."""
    try:
        return str(parse_dn(dn)[0][1])
    except (IndexError, LDAPException, ValueError):
        return dn


def normalize_dn(dn: str) -> str:
    return re.sub(r"\s*,\s*", ",", dn.strip().lower())


def in_group(wanted: str, groups: list[tuple[str, str]]) -> bool:
    """Whether the user is in a group named by DN or by name (both compared case-insensitively)."""
    if "=" in wanted:
        target = normalize_dn(wanted)
        return any(normalize_dn(dn) == target for dn, _ in groups)
    return any(name.lower() == wanted.strip().lower() for _, name in groups)


def _service(connect: Connect, settings: DirectorySettings, password: str) -> Connection:
    conn = connect(settings.bind_dn, password)
    if not conn.bind():
        description = conn.result.get("description") if conn.result else None
        raise DirectoryError(
            t(
                "The service account could not sign in to the directory ({value})",
                value=description or t("no answer"),
            )
        )
    return conn


def find_user(conn: Connection, settings: DirectorySettings, username: str) -> DirectoryUser | None:
    query = settings.user_filter.replace("{username}", escape_filter_chars(username))
    attributes = [
        settings.username_attribute,
        settings.display_name_attribute,
        settings.email_attribute,
        "memberOf",
    ]
    conn.search(settings.user_base, query, SUBTREE, attributes=attributes, size_limit=2)
    found = [e for e in conn.response or [] if e.get("type") == "searchResEntry"]
    if len(found) != 1:  # unknown, or ambiguous: never guess
        return None
    entry = found[0]
    user = DirectoryUser(
        dn=entry["dn"],
        username=(_first(entry, settings.username_attribute) or username).lower(),
        display_name=_first(entry, settings.display_name_attribute),
        email=_first(entry, settings.email_attribute),
    )
    member_of = entry.get("attributes", {}).get("memberOf") or []
    user.groups = [(dn, group_name(dn)) for dn in member_of] if settings.group_mode == "member_of" else []
    return user


def user_groups(conn: Connection, settings: DirectorySettings, user: DirectoryUser) -> list[tuple[str, str]]:
    if settings.group_mode == "member_of":
        return user.groups
    template = NESTED_GROUPS if settings.group_mode == "nested" else settings.group_filter
    query = template.replace("{user_dn}", escape_filter_chars(user.dn)).replace(
        "{username}", escape_filter_chars(user.username)
    )
    groups: list[tuple[str, str]] = []
    for entry in conn.extend.standard.paged_search(
        settings.group_base or settings.user_base,
        query,
        SUBTREE,
        attributes=["cn"],
        paged_size=500,
        generator=True,
    ):
        if entry.get("type") == "searchResEntry":
            groups.append((entry["dn"], _first(entry, "cn") or group_name(entry["dn"])))
    return groups


def authenticate(
    settings: DirectorySettings, service_password: str, username: str, password: str, connect: Connect
) -> DirectoryUser | None:
    """The user with their groups if the password is right, else None. DirectoryError: AD can't be used."""
    if not password:  # an empty password is an anonymous bind, which many directories accept
        return None
    try:
        service = _service(connect, settings, service_password)
        try:
            user = find_user(service, settings, username)
            if user is None:
                return None
            own = connect(user.dn, password)
            if not own.bind():
                return None
            own.unbind()
            user.groups = user_groups(service, settings, user)
            return user
        finally:
            service.unbind()
    except LDAPException as exc:
        raise DirectoryError(describe(exc)) from exc


@dataclass
class Access:
    roles: list[str]
    project_ids: set[int]


def access_for(
    groups: list[tuple[str, str]], mappings: list[RoleMapping], projects: dict[int, list[str]]
) -> Access:
    """Portal roles from the group mappings; projects whose groups include the user. Project members who
    have no other role become developers."""
    roles: list[str] = sorted({m.role for m in mappings if in_group(m.group, groups)})
    project_ids = {pid for pid, wanted in projects.items() if any(in_group(g, groups) for g in wanted)}
    if not roles and project_ids:
        roles = ["developer"]
    return Access(roles, project_ids)


def search_groups(
    settings: DirectorySettings, service_password: str, text: str, connect: Connect, limit: int = 20
) -> list[tuple[str, str]]:
    """Groups whose name contains text, for picking them in the portal."""
    query = f"(&(|(objectClass=group)(objectClass=groupOfNames))(cn=*{escape_filter_chars(text)}*))"
    try:
        service = _service(connect, settings, service_password)
        try:
            service.search(
                settings.group_base or settings.user_base, query, SUBTREE, attributes=["cn"], size_limit=limit
            )
            return [
                (e["dn"], _first(e, "cn") or group_name(e["dn"]))
                for e in service.response or []
                if e.get("type") == "searchResEntry"
            ]
        finally:
            service.unbind()
    except LDAPException as exc:
        raise DirectoryError(describe(exc)) from exc
