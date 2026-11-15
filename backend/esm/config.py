"""Runtime configuration, read from ESM_* environment variables (and backend/.env in development)."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ESM_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://esm:esm@localhost:5432/esm"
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


@lru_cache
def get_settings() -> Settings:
    return Settings()
