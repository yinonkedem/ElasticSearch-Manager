"""Runtime configuration, read from ESM_* environment variables (and backend/.env in development)."""

import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from esm.db.address import database_address

ENVIRONMENT_SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ESM_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://esm:esm@localhost:5432/esm"
    # Or the database's parts, as a PostgreSQL operator's Secret holds them (Tanzu Postgres: host, port,
    # database, username, password). With a host, the parts are the address. TLS: PGSSLMODE, PGSSLROOTCERT.
    database_host: str | None = None
    database_port: int = 5432
    database_name: str | None = None
    database_user: str | None = None
    database_password: SecretStr | None = None
    # Comma-separated Fernet keys. The first key encrypts; every key can decrypt (key rotation).
    master_keys: SecretStr | None = None
    # Your organization's CA certificates (PEM), trusted for clusters that have no CA of their own.
    ca_bundle: Path | None = None

    host: str = "0.0.0.0"  # noqa: S104 - the API listens on all interfaces inside its container
    port: int = 8080
    # Proxies whose X-Forwarded-* headers are trusted (the ingress controller in Kubernetes).
    forwarded_allow_ips: str = "127.0.0.1"
    # Directory with the built React UI (index.html + assets/). Unset = API only.
    static_dir: Path | None = None
    # Swagger UI loads its assets from a CDN, so it is off by default (air-gapped networks).
    api_docs: bool = False

    session_ttl_hours: int = 12
    secure_cookies: bool = True
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    password_min_length: int = 12

    log_level: str = "INFO"
    log_json: bool = True

    # Created by `esm migrate` when the users table is empty.
    bootstrap_admin_username: str | None = None
    bootstrap_admin_password: SecretStr | None = None

    # Worker liveness: the leader loop touches this file; the Kubernetes probe checks its age.
    heartbeat_file: Path = Path("/tmp/esm-heartbeat")  # noqa: S108 - /tmp is a private emptyDir in the pod

    # Which environment this portal serves (one portal per isolated network): shown on every page.
    portal_environment: str | None = None  # environment short name, e.g. "prod"
    portal_name: str | None = None  # e.g. "Production"
    portal_color: str | None = None  # banner color, e.g. "#d03b3b"

    # Housekeeping (daily): how long to keep history that is no longer current.
    deleted_retention_days: int = 30  # indices, templates... that no longer exist in the cluster
    events_retention_days: int = 400  # the change timeline
    audit_retention_days: int = 730  # who did what inside the portal

    # How the worker reads the clusters. "on_demand": only when someone presses a scan button on a cluster,
    # plus cluster health every 5 minutes, so the clusters carry almost no load from the portal.
    # "automatic": each part on its own schedule (health every 30 s, nodes every minute, indices every 5 min).
    collection: Literal["on_demand", "automatic"] = "on_demand"

    # Runbooks that come with ES Manager (a copy of the DBA team's git repository): `esm migrate` puts them
    # in a portal that has none yet. Later copies are offered under Runbooks -> Import, never applied alone.
    seed_runbooks: bool = True

    # Sample document viewer: admins see a few documents of an index, read live and never stored.
    # Off unless turned on for this portal (environment).
    sample_viewer: bool = False
    # More field-name fragments whose values the viewer hides, comma-separated (password, token...: always).
    sample_redact: str = ""

    @model_validator(mode="after")
    def _database_address(self) -> "Settings":
        password = self.database_password.get_secret_value() if self.database_password else None
        self.database_url = database_address(
            self.database_url,
            host=self.database_host,
            port=self.database_port,
            database=self.database_name,
            user=self.database_user,
            password=password,
        )
        return self

    @field_validator("portal_environment")
    @classmethod
    def _environment_short_name(cls, value: str | None) -> str | None:
        slug = (value or "").strip().lower()
        if not slug:
            return None
        if not ENVIRONMENT_SLUG.fullmatch(slug):
            raise ValueError("use a short name such as prod: lowercase letters, digits and dashes (up to 32)")
        return slug


@lru_cache
def get_settings() -> Settings:
    return Settings()
