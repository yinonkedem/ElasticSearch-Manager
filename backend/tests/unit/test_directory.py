"""Active Directory sign-in against ldap3's in-memory directory: users, passwords, groups and access."""

from typing import Any

import pytest
from ldap3 import MOCK_SYNC, OFFLINE_AD_2012_R2, Connection, Server
from pydantic import ValidationError

from esm.auth import directory
from esm.auth.directory import DirectorySettings, RoleMapping

BASE = "DC=example,DC=local"
SERVICE = f"CN=svc-esm,OU=Service,{BASE}"
DANA = f"CN=Dana Levi,OU=People,{BASE}"
DBA = f"CN=ES-DBA,OU=Groups,{BASE}"
PAYMENTS = f"CN=ES-Payments,OU=Groups,{BASE}"


def mock_directory() -> directory.Connect:
    server = Server("ad.example.local", get_info=OFFLINE_AD_2012_R2)
    setup = Connection(server, user=SERVICE, password="svc-pass", client_strategy=MOCK_SYNC)
    setup.strategy.add_entry(
        SERVICE, {"objectClass": ["user"], "sAMAccountName": "svc-esm", "userPassword": "svc-pass"}
    )
    setup.strategy.add_entry(
        DANA,
        {
            "objectClass": ["user"],
            "sAMAccountName": "dana",
            "displayName": "Dana Levi",
            "mail": "dana@example.local",
            "userPassword": "dana-pass",
            "memberOf": [PAYMENTS],
        },
    )
    for group in (DBA, PAYMENTS):
        members = [DANA] if group == PAYMENTS else []
        setup.strategy.add_entry(
            group, {"objectClass": ["group"], "cn": directory.group_name(group), "member": members}
        )

    def connect(user: str, password: str) -> Connection:
        return Connection(
            server, user=user, password=password, client_strategy=MOCK_SYNC, raise_exceptions=False
        )

    return connect


def settings(**overrides: Any) -> DirectorySettings:
    values: dict[str, Any] = {
        "enabled": True,
        "urls": ["ldaps://ad.example.local:636"],
        "bind_dn": SERVICE,
        "user_base": BASE,
        # The mock does not know AD's objectCategory shorthand or the nested-group matching rule.
        "user_filter": "(&(objectClass=user)(sAMAccountName={username}))",
        "group_mode": "member_of",
    }
    return DirectorySettings(**(values | overrides))


def test_sign_in_with_the_users_own_password() -> None:
    connect = mock_directory()
    user = directory.authenticate(settings(), "svc-pass", "dana", "dana-pass", connect)
    assert user is not None
    assert (user.username, user.display_name, user.email) == ("dana", "Dana Levi", "dana@example.local")
    assert user.groups == [(PAYMENTS, "ES-Payments")]


@pytest.mark.parametrize(
    ("username", "password"), [("dana", "wrong"), ("nobody", "x"), ("dana", ""), ("*", "dana-pass")]
)
def test_wrong_passwords_unknown_users_and_tricks_fail(username: str, password: str) -> None:
    # "" would be an anonymous bind, which directories accept; "*" must not match every user.
    assert directory.authenticate(settings(), "svc-pass", username, password, mock_directory()) is None


def test_groups_from_a_search() -> None:
    config = settings(group_mode="filter", group_filter="(&(objectClass=group)(member={user_dn}))")
    user = directory.authenticate(config, "svc-pass", "dana", "dana-pass", mock_directory())
    assert user is not None and [name for _, name in user.groups] == ["ES-Payments"]


def test_a_broken_service_account_is_a_directory_problem() -> None:
    with pytest.raises(directory.DirectoryError, match="service account"):
        directory.authenticate(settings(), "wrong", "dana", "dana-pass", mock_directory())


def test_access_from_groups() -> None:
    groups = [(PAYMENTS, "ES-Payments"), (DBA, "ES-DBA")]
    mappings = [
        RoleMapping(group="es-dba", role="admin"),
        RoleMapping(group="CN=ES-Viewers,OU=Groups,DC=x", role="viewer"),
    ]
    access = directory.access_for(groups, mappings, {1: ["ES-Payments"], 2: ["ES-Orders"]})
    assert (access.roles, access.project_ids) == (["admin"], {1})
    # In a project group only: a developer of that project.
    access = directory.access_for(
        [(PAYMENTS, "ES-Payments")], mappings, {1: [f"cn=es-payments, ou=groups, {BASE.lower()}"]}
    )
    assert (access.roles, access.project_ids) == (["developer"], {1})
    assert directory.access_for([], mappings, {1: ["ES-Payments"]}).roles == []  # no access at all


def test_settings_require_ldaps_and_a_username_placeholder() -> None:
    with pytest.raises(ValidationError, match="ldaps://"):
        DirectorySettings(urls=["ldap://ad.example.local"])
    with pytest.raises(ValidationError, match="username"):
        DirectorySettings(user_filter="(objectClass=user)")
    assert directory.NESTED_GROUPS.replace("{user_dn}", "x").endswith("1.2.840.113556.1.4.1941:=x))")
