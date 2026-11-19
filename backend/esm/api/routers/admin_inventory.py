"""Admin: environments and cluster registration (with "Test connection")."""

from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlparse

from cryptography import x509
from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select

from esm import i18n
from esm.api.deps import AdminUser, AppSettings, DbSession, client_ip
from esm.api.schemas import EnvironmentOut
from esm.clusters import check_connection, connection, credentials_payload, secret_box
from esm.crypto import MasterKeyMissing, SecretBox
from esm.db.models import Cluster, Collector, Environment
from esm.i18n import t
from esm.portal_audit import record

router = APIRouter(prefix="/api/admin", tags=["admin"])


# ---------------------------------------------------------------- environments
class EnvironmentIn(BaseModel):
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,31}$")
    name: str = Field(min_length=1, max_length=64)
    is_production: bool = False
    sort_order: int = 100


class EnvironmentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    is_production: bool | None = None
    sort_order: int | None = None


@router.post("/environments", status_code=status.HTTP_201_CREATED)
async def create_environment(
    body: EnvironmentIn, request: Request, db: DbSession, admin: AdminUser
) -> EnvironmentOut:
    if await db.scalar(select(Environment.id).where(Environment.slug == body.slug)):
        raise HTTPException(
            status.HTTP_409_CONFLICT, t("Environment '{slug}' already exists", slug=body.slug)
        )
    env = Environment(**body.model_dump())
    db.add(env)
    await db.flush()
    record(
        db,
        "environment.create",
        user=admin,
        target_type="environment",
        target_id=env.id,
        details=body.model_dump(),
        ip=client_ip(request),
    )
    await db.commit()
    return EnvironmentOut.model_validate(env)


@router.patch("/environments/{env_id}")
async def update_environment(
    env_id: int, body: EnvironmentUpdate, request: Request, db: DbSession, admin: AdminUser
) -> EnvironmentOut:
    env = await db.get(Environment, env_id)
    if env is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Environment not found"))
    changes = body.model_dump(exclude_none=True)
    for key, value in changes.items():
        setattr(env, key, value)
    record(
        db,
        "environment.update",
        user=admin,
        target_type="environment",
        target_id=env.id,
        details=changes,
        ip=client_ip(request),
    )
    await db.commit()
    return EnvironmentOut.model_validate(env)


@router.delete("/environments/{env_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_environment(env_id: int, request: Request, db: DbSession, admin: AdminUser) -> Response:
    env = await db.get(Environment, env_id)
    if env is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Environment not found"))
    if await db.scalar(select(func.count()).select_from(Cluster).where(Cluster.environment_id == env_id)):
        raise HTTPException(status.HTTP_409_CONFLICT, t("Move or delete this environment's clusters first"))
    await db.delete(env)
    record(
        db,
        "environment.delete",
        user=admin,
        target_type="environment",
        target_id=env_id,
        details={"slug": env.slug},
        ip=client_ip(request),
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- clusters
def _hosts(value: list[str]) -> list[str]:
    out: list[str] = []
    for raw in value:
        host = raw.strip().rstrip("/")
        parsed = urlparse(host)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError(t("'{raw}' is not a node URL like https://es-node-01:9200", raw=raw))
        if host not in out:
            out.append(host)
    if not out:
        raise ValueError(t("Add at least one node URL"))
    return out


def _ca(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    try:
        certificates = x509.load_pem_x509_certificates(value.encode())
    except ValueError as exc:
        raise ValueError(
            t("The CA certificate must be PEM text starting with -----BEGIN CERTIFICATE-----")
        ) from exc
    if not certificates:
        raise ValueError(t("No certificate found in the CA text"))
    return value.strip() + "\n"


class ConnectionFields(BaseModel):
    hosts: list[str] = Field(min_length=1, max_length=20)
    auth_type: Literal["basic", "api_key", "none"] = "basic"
    username: str | None = Field(default=None, max_length=256)
    password: str | None = Field(default=None, max_length=1024)
    api_key: str | None = Field(default=None, max_length=4096)
    ca_pem: str | None = Field(default=None, max_length=200_000)
    tls_mode: Literal["strict", "relaxed", "insecure"] = "strict"

    _check_hosts = field_validator("hosts")(_hosts)
    _check_ca = field_validator("ca_pem")(_ca)


class ClusterCreate(ConnectionFields):
    environment_id: int
    name: str = Field(min_length=1, max_length=128)
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    kibana_url: str | None = Field(default=None, max_length=512)
    enabled: bool = True


class ClusterUpdate(BaseModel):
    environment_id: int | None = None
    name: str | None = Field(default=None, min_length=1, max_length=128)
    hosts: list[str] | None = Field(default=None, min_length=1, max_length=20)
    auth_type: Literal["basic", "api_key", "none"] | None = None
    username: str | None = Field(default=None, max_length=256)
    password: str | None = Field(default=None, max_length=1024)
    api_key: str | None = Field(default=None, max_length=4096)
    ca_pem: str | None = Field(default=None, max_length=200_000)
    clear_ca: bool = False
    tls_mode: Literal["strict", "relaxed", "insecure"] | None = None
    kibana_url: str | None = Field(default=None, max_length=512)
    enabled: bool | None = None

    _check_hosts = field_validator("hosts")(lambda v: None if v is None else _hosts(v))
    _check_ca = field_validator("ca_pem")(_ca)


class ConnectionTest(ConnectionFields):
    # Editing an existing cluster: an empty password/API key means "use the stored one".
    cluster_id: int | None = None


class ClusterAdminOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    environment_id: int
    environment: str
    collector: str
    slug: str
    name: str
    hosts: list[str]
    kibana_url: str | None
    auth_type: str
    username: str | None
    has_secret: bool
    has_sample_account: bool  # an account saved for the sample document viewer
    has_ca: bool
    tls_mode: str
    enabled: bool
    status: str
    status_message: str | None
    version: str | None
    es_cluster_name: str | None
    cluster_uuid: str | None
    last_seen_at: datetime | None
    created_at: datetime


def _box(settings: AppSettings) -> SecretBox:
    try:
        return secret_box(settings)
    except MasterKeyMissing as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc


def _out(cluster: Cluster, box: SecretBox | None) -> ClusterAdminOut:
    creds: dict[str, Any] = {}
    if cluster.credentials_enc and box:
        try:
            creds = box.decrypt(cluster.credentials_enc)
        except MasterKeyMissing:
            creds = {}
    return ClusterAdminOut(
        id=cluster.id,
        environment_id=cluster.environment_id,
        environment=cluster.environment.slug,
        collector=cluster.collector.name,
        slug=cluster.slug,
        name=cluster.name,
        hosts=cluster.hosts,
        kibana_url=cluster.kibana_url,
        auth_type=cluster.auth_type,
        username=creds.get("username"),
        has_secret=bool(creds.get("password") or creds.get("api_key")),
        has_sample_account=bool(cluster.sample_credentials_enc),
        has_ca=bool(cluster.ca_pem),
        tls_mode=cluster.tls_mode,
        enabled=cluster.enabled,
        status=cluster.status,
        status_message=i18n.render(cluster.status_message),
        version=cluster.version,
        es_cluster_name=cluster.es_cluster_name,
        cluster_uuid=cluster.cluster_uuid,
        last_seen_at=cluster.last_seen_at,
        created_at=cluster.created_at,
    )


async def _get_cluster(db: DbSession, cluster_id: int) -> Cluster:
    cluster = await db.get(Cluster, cluster_id)
    if cluster is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Cluster not found"))
    return cluster


@router.get("/clusters")
async def list_clusters(db: DbSession, _: AdminUser, settings: AppSettings) -> list[ClusterAdminOut]:
    clusters = await db.scalars(select(Cluster).order_by(Cluster.environment_id, Cluster.name))
    try:
        box: SecretBox | None = secret_box(settings)
    except MasterKeyMissing:
        box = None
    return [_out(c, box) for c in clusters]


@router.post("/clusters", status_code=status.HTTP_201_CREATED)
async def create_cluster(
    body: ClusterCreate, request: Request, db: DbSession, admin: AdminUser, settings: AppSettings
) -> ClusterAdminOut:
    box = _box(settings)
    if not await db.get(Environment, body.environment_id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, t("Unknown environment"))
    if await db.scalar(select(Cluster.id).where(Cluster.slug == body.slug)):
        raise HTTPException(
            status.HTTP_409_CONFLICT, t("A cluster with short name '{slug}' already exists", slug=body.slug)
        )
    central = await db.scalar(select(Collector).where(Collector.kind == "central"))
    assert central is not None
    cluster = Cluster(
        environment_id=body.environment_id,
        collector_id=central.id,
        slug=body.slug,
        name=body.name,
        hosts=body.hosts,
        kibana_url=body.kibana_url,
        auth_type=body.auth_type,
        ca_pem=body.ca_pem,
        tls_mode=body.tls_mode,
        enabled=body.enabled,
        credentials_enc=box.encrypt(
            credentials_payload(body.auth_type, body.username, body.password, body.api_key)
        ),
    )
    db.add(cluster)
    await db.flush()
    record(
        db,
        "cluster.create",
        user=admin,
        target_type="cluster",
        target_id=cluster.id,
        details={"slug": body.slug, "hosts": body.hosts, "tls_mode": body.tls_mode},
        ip=client_ip(request),
    )
    await db.commit()
    await db.refresh(cluster)
    return _out(cluster, box)


@router.get("/clusters/{cluster_id}")
async def get_cluster(cluster_id: int, db: DbSession, _: AdminUser, settings: AppSettings) -> ClusterAdminOut:
    return _out(await _get_cluster(db, cluster_id), _box(settings))


@router.patch("/clusters/{cluster_id}")
async def update_cluster(
    cluster_id: int,
    body: ClusterUpdate,
    request: Request,
    db: DbSession,
    admin: AdminUser,
    settings: AppSettings,
) -> ClusterAdminOut:
    box = _box(settings)
    cluster = await _get_cluster(db, cluster_id)
    changed: list[str] = []
    if body.environment_id is not None and body.environment_id != cluster.environment_id:
        if not await db.get(Environment, body.environment_id):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, t("Unknown environment"))
        cluster.environment_id = body.environment_id
        changed.append("environment")
    for key in ("name", "hosts", "tls_mode", "kibana_url", "enabled"):
        value = getattr(body, key)
        if value is not None and value != getattr(cluster, key):
            setattr(cluster, key, value)
            changed.append(key)
    if body.clear_ca:
        cluster.ca_pem = None
        changed.append("ca_pem")
    elif body.ca_pem is not None:
        cluster.ca_pem = body.ca_pem
        changed.append("ca_pem")
    if body.auth_type is not None or body.username is not None or body.password or body.api_key:
        old = box.decrypt(cluster.credentials_enc) if cluster.credentials_enc else {}
        auth_type = body.auth_type or cluster.auth_type
        cluster.auth_type = auth_type
        cluster.credentials_enc = box.encrypt(
            credentials_payload(
                auth_type,
                body.username if body.username is not None else old.get("username"),
                body.password or old.get("password"),
                body.api_key or old.get("api_key"),
            )
        )
        changed.append("credentials")
    record(
        db,
        "cluster.update",
        user=admin,
        target_type="cluster",
        target_id=cluster.id,
        details={"changed": changed},
        ip=client_ip(request),
    )
    await db.commit()
    await db.refresh(cluster)
    return _out(cluster, box)


@router.delete("/clusters/{cluster_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_cluster(cluster_id: int, request: Request, db: DbSession, admin: AdminUser) -> Response:
    cluster = await _get_cluster(db, cluster_id)
    record(
        db,
        "cluster.delete",
        user=admin,
        target_type="cluster",
        target_id=cluster.id,
        details={"slug": cluster.slug},
        ip=client_ip(request),
    )
    await db.delete(cluster)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/clusters/test")
async def test_connection(
    body: ConnectionTest, request: Request, db: DbSession, admin: AdminUser, settings: AppSettings
) -> dict[str, Any]:
    creds = credentials_payload(body.auth_type, body.username, body.password, body.api_key)
    existing: Cluster | None = None
    if body.cluster_id is not None:
        existing = await _get_cluster(db, body.cluster_id)
        if existing.credentials_enc and not (body.password or body.api_key):
            stored = _box(settings).decrypt(existing.credentials_enc)
            creds = credentials_payload(
                body.auth_type,
                body.username or stored.get("username"),
                stored.get("password"),
                stored.get("api_key"),
            )
    ca_pem = body.ca_pem if body.ca_pem is not None else (existing.ca_pem if existing else None)
    result = await check_connection(connection(body.hosts, body.tls_mode, ca_pem, creds), settings)

    uuid = (result.get("cluster") or {}).get("uuid")
    if uuid:
        duplicate = await db.scalar(
            select(Cluster).where(Cluster.cluster_uuid == uuid, Cluster.id != (body.cluster_id or 0))
        )
        if duplicate:
            result["warnings"].append(
                t("This cluster is already registered as '{name}'.", name=duplicate.name),
            )
    record(
        db,
        "cluster.test",
        user=admin,
        target_type="cluster",
        target_id=body.cluster_id,
        details={"hosts": body.hosts, "ok": result["ok"]},
        ip=client_ip(request),
    )
    await db.commit()
    return result


@router.delete("/clusters/{cluster_id}/sample-account", status_code=status.HTTP_204_NO_CONTENT)
async def forget_sample_account(
    cluster_id: int, request: Request, db: DbSession, admin: AdminUser
) -> Response:
    """Delete the account saved for the sample document viewer of this cluster."""
    cluster = await _get_cluster(db, cluster_id)
    if cluster.sample_credentials_enc:
        cluster.sample_credentials_enc = None
        record(
            db,
            "cluster.sample_account_deleted",
            user=admin,
            target_type="cluster",
            target_id=cluster.id,
            ip=client_ip(request),
        )
        await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
