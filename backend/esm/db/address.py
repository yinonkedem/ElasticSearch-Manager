"""The address of the portal's PostgreSQL, from ESM_DATABASE_URL or from its parts.

PostgreSQL operators hand out a database as parts in a Secret (Tanzu Postgres' app user Secret: host, port,
database, username, password), and other tools write libpq addresses (postgresql://...?sslmode=require).
Both become the one asyncpg address the portal uses. TLS follows libpq too: sslmode in the address, or the
PGSSLMODE and PGSSLROOTCERT environment variables, which asyncpg reads.
"""

import os

from sqlalchemy.engine import URL, make_url

DRIVER = "postgresql+asyncpg"
# Names other tools give PostgreSQL addresses: all mean the same database here.
POSTGRES_SCHEMES = {
    "postgres",
    "postgresql",
    "postgresql+asyncpg",
    "postgresql+psycopg",
    "postgresql+psycopg2",
}


def database_address(
    url: str,
    *,
    host: str | None = None,
    port: int = 5432,
    database: str | None = None,
    user: str | None = None,
    password: str | None = None,
) -> str:
    """The asyncpg address: built from the parts when a host is given, else `url` in any PostgreSQL form."""
    if host:
        address = URL.create(
            DRIVER, username=user, password=password, host=host, port=port, database=database
        )
    else:
        address = make_url(url)
        if address.drivername not in POSTGRES_SCHEMES:
            raise ValueError(f"not a PostgreSQL address: {address.drivername}://...")
        address = address.set(drivername=DRIVER)
    query = dict(address.query)
    # libpq's names, which asyncpg calls otherwise (it reads PGSSLROOTCERT itself).
    if "sslmode" in query:
        query.setdefault("ssl", query.pop("sslmode"))
    if root := query.pop("sslrootcert", None):
        os.environ.setdefault("PGSSLROOTCERT", str(root))
    return address.set(query=query).render_as_string(hide_password=False)
