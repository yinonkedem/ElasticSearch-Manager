"""The portal's PostgreSQL address: any PostgreSQL form, or the parts a PostgreSQL operator's Secret holds."""

import os

import pytest
from sqlalchemy.engine import make_url

from esm.config import Settings
from esm.db.address import database_address


def test_any_postgresql_address_becomes_the_asyncpg_one() -> None:
    for written in (
        "postgresql://esm:pw@db.example.local:5432/esm",
        "postgres://esm:pw@db.example.local:5432/esm",
        "postgresql+psycopg2://esm:pw@db.example.local:5432/esm",
        "postgresql+asyncpg://esm:pw@db.example.local:5432/esm",
    ):
        assert database_address(written) == "postgresql+asyncpg://esm:pw@db.example.local:5432/esm"
    with pytest.raises(ValueError, match="not a PostgreSQL address"):
        database_address("mysql://esm:pw@db.example.local/esm")


def test_libpq_tls_settings_are_understood(monkeypatch: pytest.MonkeyPatch) -> None:
    # Recorded first, so the variable the code sets is removed again after the test.
    monkeypatch.setenv("PGSSLROOTCERT", "placeholder")
    monkeypatch.delenv("PGSSLROOTCERT")
    address = database_address(
        "postgresql://esm:pw@esm-postgres:5432/esm?sslmode=verify-ca&sslrootcert=/etc/esm/database/ca.crt"
    )
    assert address == "postgresql+asyncpg://esm:pw@esm-postgres:5432/esm?ssl=verify-ca"
    # asyncpg reads the CA from libpq's variable; one set on purpose is kept.
    assert os.environ["PGSSLROOTCERT"] == "/etc/esm/database/ca.crt"
    monkeypatch.setenv("PGSSLROOTCERT", "/mine/ca.crt")
    database_address("postgresql://esm:pw@esm-postgres/esm?sslrootcert=/other/ca.crt")
    assert os.environ["PGSSLROOTCERT"] == "/mine/ca.crt"


def test_the_parts_of_an_operator_secret_make_the_address() -> None:
    # Tanzu Postgres' app user Secret: host, port, database, username, password (any characters).
    settings = Settings(
        database_url="postgresql+asyncpg://ignored:ignored@ignored/ignored",
        database_host="esm-postgres",
        database_port=5433,
        database_name="esm",
        database_user="esm",
        database_password="p@ss:w/rd%#?&",
    )
    url = make_url(settings.database_url)
    assert (url.drivername, url.host, url.port, url.database, url.username) == (
        "postgresql+asyncpg",
        "esm-postgres",
        5433,
        "esm",
        "esm",
    )
    assert url.password == "p@ss:w/rd%#?&"
    # Without a host, the address stays the one given.
    assert Settings(database_url="postgres://a:b@h/d").database_url == "postgresql+asyncpg://a:b@h/d"
