"""Read-only views of clusters: fleet overview, cluster detail, nodes, indices, objects, charts."""

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from esm import components, i18n
from esm.api.deps import AppSettings, DbSession, ViewerUser
from esm.db.models import Cluster, ClusterState, Environment, EsDataStream, EsIndex, EsNode, EsObject
from esm.es import api
from esm.i18n import t
from esm.ingest.objects import LABELS
from esm.telemetry.reader import CLUSTER_SERIES

router = APIRouter(prefix="/api", tags=["fleet"])

RangeName = Literal["1h", "6h", "24h", "7d", "30d", "90d"]


class ClusterCard(BaseModel):
    id: int
    slug: str
    name: str
    environment: str
    collector: str
    enabled: bool
    status: str
    status_message: str | None
    health: str | None
    version: str | None
    license_type: str | None
    license_expires_at: datetime | None
    last_seen_at: datetime | None
    tls_mode: str
    nodes: int | None = None
    data_nodes: int | None = None
    active_shards: int | None = None
    unassigned_shards: int | None = None
    pending_tasks: int | None = None
    indices: int | None = None
    docs: int | None = None
    store_bytes: int | None = None
    disk_pct_max: float | None = None
    heap_pct_max: float | None = None
    cpu_pct_max: float | None = None
    indexing_rate: float | None = None
    search_rate: float | None = None


class EnvironmentFleet(BaseModel):
    id: int
    slug: str
    name: str
    is_production: bool
    clusters: list[ClusterCard]


def card(cluster: Cluster, state: ClusterState | None) -> ClusterCard:
    summary = state.summary if state else {}
    health, nodes, indices = summary.get("health", {}), summary.get("nodes", {}), summary.get("indices", {})
    return ClusterCard(
        id=cluster.id,
        slug=cluster.slug,
        name=cluster.name,
        environment=cluster.environment.slug,
        collector=cluster.collector.name,
        enabled=cluster.enabled,
        status=cluster.status,
        status_message=i18n.render(cluster.status_message),
        health=cluster.health,
        version=cluster.version,
        license_type=cluster.license_type,
        license_expires_at=cluster.license_expires_at,
        last_seen_at=cluster.last_seen_at,
        tls_mode=cluster.tls_mode,
        nodes=health.get("nodes"),
        data_nodes=health.get("data_nodes"),
        active_shards=health.get("active_shards"),
        unassigned_shards=health.get("unassigned_shards"),
        pending_tasks=health.get("pending_tasks"),
        indices=indices.get("count"),
        docs=indices.get("docs"),
        store_bytes=indices.get("store_bytes"),
        disk_pct_max=nodes.get("disk_pct_max"),
        heap_pct_max=nodes.get("heap_pct_max"),
        cpu_pct_max=nodes.get("cpu_pct_max"),
        indexing_rate=indices.get("indexing_rate"),
        search_rate=indices.get("search_rate"),
    )


async def get_cluster_or_404(db: DbSession, cluster_id: int) -> Cluster:
    cluster = await db.get(Cluster, cluster_id)
    if cluster is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Cluster not found"))
    return cluster


@router.get("/fleet")
async def fleet(db: DbSession, _: ViewerUser) -> list[EnvironmentFleet]:
    envs = list(await db.scalars(select(Environment).order_by(Environment.sort_order, Environment.name)))
    clusters = list(await db.scalars(select(Cluster).order_by(Cluster.name)))
    states = {s.cluster_id: s for s in await db.scalars(select(ClusterState))}
    return [
        EnvironmentFleet(
            id=env.id,
            slug=env.slug,
            name=env.name,
            is_production=env.is_production,
            clusters=[card(c, states.get(c.id)) for c in clusters if c.environment_id == env.id],
        )
        for env in envs
    ]


class ClusterDetail(ClusterCard):
    hosts: list[str]
    kibana_url: str | None
    es_cluster_name: str | None
    cluster_uuid: str | None
    capabilities: dict[str, Any]
    summary: dict[str, Any]
    jobs: dict[str, Any]
    # on_demand: the portal reads the cluster when someone scans it (and its health every 5 minutes).
    collection: Literal["on_demand", "automatic"]


@router.get("/clusters/{cluster_id}")
async def cluster_detail(
    cluster_id: int, db: DbSession, settings: AppSettings, _: ViewerUser
) -> ClusterDetail:
    cluster = await get_cluster_or_404(db, cluster_id)
    state = await db.get(ClusterState, cluster_id)
    return ClusterDetail(
        **card(cluster, state).model_dump(),
        hosts=cluster.hosts,
        kibana_url=cluster.kibana_url,
        es_cluster_name=cluster.es_cluster_name,
        cluster_uuid=cluster.cluster_uuid,
        capabilities=api.capabilities_out(cluster.capabilities),
        summary=state.summary if state else {},
        jobs=state.jobs if state else {},
        collection=settings.collection,
    )


class NodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    node_id: str
    name: str
    host: str | None
    ip: str | None
    version: str | None
    roles: list[str]
    tier: str
    os: str | None
    jvm_version: str | None
    cpu_count: int | None
    heap_max_bytes: int | None
    stats: dict[str, Any]
    attributes: dict[str, Any]
    last_seen_at: datetime | None
    left_at: datetime | None


TIER_ORDER = ("data_hot", "data_warm", "data_cold", "data_frozen", "data_content", "data")


def node_tier(roles: list[str]) -> str:
    if "data" in roles:  # the generic data role holds every tier
        return "data (all tiers)"
    for role in TIER_ORDER:
        if role in roles:
            return role.removeprefix("data_") if role != "data" else "data"
    if "master" in roles:
        return "master"
    if "ingest" in roles:
        return "ingest"
    return "coordinating" if not roles else roles[0]


@router.get("/clusters/{cluster_id}/nodes")
async def cluster_nodes(cluster_id: int, db: DbSession, _: ViewerUser) -> list[NodeOut]:
    await get_cluster_or_404(db, cluster_id)
    rows = await db.scalars(select(EsNode).where(EsNode.cluster_id == cluster_id).order_by(EsNode.name))
    return [NodeOut.model_validate({**row.__dict__, "tier": node_tier(row.roles)}) for row in rows]


class ComponentOut(BaseModel):
    kind: str  # logstash, beats, filebeat, metricbeat, kibana, elastic-agent...
    version: str | None
    how: Literal["connects", "sends data"]
    last: str | None
    detail: str | None  # the nodes it connects to


class ServerNodeOut(BaseModel):
    name: str | None
    version: str | None
    roles: list[str]
    left: bool


class ServerOut(BaseModel):
    name: str | None
    ip: str | None
    node: ServerNodeOut | None  # an Elasticsearch node of this cluster
    os: str | None
    components: list[ComponentOut]


class ConnectionOut(BaseModel):
    ip: str
    kind: str
    agent: str
    version: str | None
    nodes: list[str]
    requests: int
    last: str | None
    open: bool = False


class ModelOut(BaseModel):
    id: str | None
    kind: str  # llm, embedding, rerank, other
    task: str | None
    service: str | None
    model: str | None
    url: str | None
    built_in: bool


class TrainedModelOut(BaseModel):
    id: str | None
    state: str
    allocations: int | None


class ComponentsOut(BaseModel):
    """What else works with the cluster, from its last Components scan (esm.components)."""

    scanned_at: str | None
    servers: list[ServerOut]
    other_connections: list[ConnectionOut]  # programs not from Elastic (scripts, curl from elsewhere...)
    names: dict[str, Any]  # what index names tell: Beats versions, monitoring, Logstash, Kibana, Fleet
    activity_ok: bool  # False: the account may not count the Beats data (see errors)
    activity_since: str | None
    inference: list[ModelOut]
    models: list[TrainedModelOut]
    errors: dict[str, Any]


@router.get("/clusters/{cluster_id}/components")
async def cluster_components(cluster_id: int, db: DbSession, _: ViewerUser) -> ComponentsOut:
    await get_cluster_or_404(db, cluster_id)
    state = await db.get(ClusterState, cluster_id)
    found: dict[str, Any] = ((state.summary if state else None) or {}).get("components") or {}
    rows = await db.scalars(select(EsNode).where(EsNode.cluster_id == cluster_id).order_by(EsNode.name))
    nodes = [
        {
            "name": r.name,
            "host": r.host,
            "ip": r.ip,
            "version": r.version,
            "roles": r.roles,
            "os": r.os,
            "left_at": r.left_at,
        }
        for r in rows
    ]
    activity = found.get("activity") or {}
    return ComponentsOut(
        scanned_at=found.get("at"),
        servers=[ServerOut.model_validate(s) for s in components.servers(nodes, found)],
        other_connections=[
            ConnectionOut.model_validate(c)
            for c in found.get("connections") or []
            if c.get("kind") in ("curl", "other")
        ],
        names=found.get("names") or {},
        activity_ok=bool(activity.get("ok")),
        activity_since=activity.get("since"),
        inference=[ModelOut.model_validate(m) for m in found.get("inference") or []],
        models=[TrainedModelOut.model_validate(m) for m in found.get("models") or []],
        errors=found.get("errors") or {},
    )


class IndexOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    uuid: str
    name: str
    data_stream: str | None
    family_key: str | None
    health: str | None
    status: str | None
    hidden: bool
    system: bool
    primaries: int | None
    replicas: int | None
    docs_count: int | None
    top_level_docs: int | None
    store_bytes: int | None
    pri_store_bytes: int | None
    created_at_es: datetime | None
    index_mode: str | None
    content: str | None
    ds_type: str | None
    aliases: list[Any]
    lifecycle: dict[str, Any] | None
    lifecycle_error: str | None
    field_count: int | None
    fields_limit: int | None
    mapping_hash: str | None
    indexing_rate: float | None
    search_rate: float | None
    # Since when the scans saw no search (write) on it, up to its last scan; None: not known yet.
    no_search_since: datetime | None
    no_write_since: datetime | None
    last_seen_at: datetime | None
    pri_segments: int | None


@router.get("/clusters/{cluster_id}/indices")
async def cluster_indices(
    cluster_id: int,
    db: DbSession,
    _: ViewerUser,
    q: str | None = None,
    include_hidden: bool = False,
    limit: int = Query(default=2000, le=10000),
) -> list[IndexOut]:
    await get_cluster_or_404(db, cluster_id)
    query = select(EsIndex).where(EsIndex.cluster_id == cluster_id, EsIndex.deleted_at.is_(None))
    if not include_hidden:
        query = query.where(
            EsIndex.hidden.is_(False), EsIndex.system.is_(False), ~EsIndex.name.startswith(".")
        )
    if q:
        query = query.where(EsIndex.name.ilike(f"%{q}%"))
    rows = await db.scalars(query.order_by(EsIndex.store_bytes.desc().nulls_last()).limit(limit))
    return [IndexOut.model_validate(row) for row in rows]


class DataStreamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    ds_type: str | None
    dataset: str | None
    namespace: str | None
    template: str | None
    ilm_policy: str | None
    lifecycle: dict[str, Any] | None
    managed_by: str | None
    index_mode: str | None
    generation: int | None
    backing_count: int | None
    write_index: str | None
    health: str | None
    hidden: bool
    system: bool
    store_bytes: int | None
    max_timestamp: datetime | None


@router.get("/clusters/{cluster_id}/data-streams")
async def cluster_data_streams(
    cluster_id: int, db: DbSession, _: ViewerUser, include_hidden: bool = False
) -> list[DataStreamOut]:
    await get_cluster_or_404(db, cluster_id)
    query = select(EsDataStream).where(
        EsDataStream.cluster_id == cluster_id, EsDataStream.deleted_at.is_(None)
    )
    if not include_hidden:
        query = query.where(EsDataStream.hidden.is_(False), EsDataStream.system.is_(False))
    return [DataStreamOut.model_validate(r) for r in await db.scalars(query.order_by(EsDataStream.name))]


class ObjectOut(BaseModel):
    kind: str
    label: str
    name: str
    builtin: bool
    managed_by_esm: bool
    summary: dict[str, Any]
    info: dict[str, Any]
    first_seen_at: datetime
    last_seen_at: datetime | None


def object_summary(kind: str, body: dict[str, Any]) -> dict[str, Any]:
    """The few attributes worth a column in a list."""
    if kind == "index_template":
        return {
            "patterns": body.get("index_patterns"),
            "priority": body.get("priority"),
            "data_stream": "data_stream" in body,
            "composed_of": body.get("composed_of", []),
        }
    if kind == "legacy_template":
        return {"patterns": body.get("index_patterns"), "order": body.get("order")}
    if kind == "component_template":
        template = body.get("template", {})
        return {"has_settings": "settings" in template, "has_mappings": "mappings" in template}
    if kind == "ilm_policy":
        phases = body.get("phases", {})
        delete_after = (phases.get("delete") or {}).get("min_age")
        return {"phases": list(phases), "delete_after": delete_after}
    if kind == "slm_policy":
        return {"schedule": body.get("schedule"), "repository": body.get("repository")}
    if kind == "snapshot_repository":
        return {"type": body.get("type")}
    if kind == "user":
        return {
            "roles": body.get("roles"),
            "full_name": body.get("full_name"),
            "enabled": body.get("enabled"),
        }
    if kind == "role":
        return {"cluster": body.get("cluster"), "indices": [i.get("names") for i in body.get("indices", [])]}
    if kind == "role_mapping":
        return {"roles": body.get("roles"), "enabled": body.get("enabled")}
    if kind == "api_key":
        return {
            "name": body.get("name"),
            "owner": body.get("username"),
            "expiration": body.get("expiration"),
            "creation": body.get("creation"),
        }
    if kind == "ingest_pipeline":
        return {"description": body.get("description"), "processors": len(body.get("processors", []))}
    return {}


@router.get("/clusters/{cluster_id}/objects")
async def cluster_objects(
    cluster_id: int, kind: str, db: DbSession, _: ViewerUser, include_builtin: bool = False
) -> list[ObjectOut]:
    await get_cluster_or_404(db, cluster_id)
    query = select(EsObject).where(
        EsObject.cluster_id == cluster_id, EsObject.kind == kind, EsObject.deleted_at.is_(None)
    )
    if not include_builtin:
        query = query.where(EsObject.builtin.is_(False))
    rows = await db.scalars(query.order_by(EsObject.name))
    return [
        ObjectOut(
            kind=r.kind,
            label=LABELS.get(r.kind, r.kind),
            name=r.name,
            builtin=r.builtin,
            managed_by_esm=r.managed_by_esm,
            summary=object_summary(r.kind, r.body),
            info=r.info,
            first_seen_at=r.first_seen_at,
            last_seen_at=r.last_seen_at,
        )
        for r in rows
    ]


@router.get("/clusters/{cluster_id}/objects/{kind}/{name}")
async def cluster_object(
    cluster_id: int, kind: str, name: str, db: DbSession, _: ViewerUser
) -> dict[str, Any]:
    row = await db.get(EsObject, (cluster_id, kind, name))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("Not found"))
    return {"kind": kind, "name": name, "body": row.body, "info": row.info, "builtin": row.builtin}


@router.get("/clusters/{cluster_id}/metrics")
async def cluster_metrics(
    cluster_id: int, request: Request, db: DbSession, _: ViewerUser, range: RangeName = "24h"
) -> dict[str, Any]:
    await get_cluster_or_404(db, cluster_id)
    result: dict[str, Any] = await request.app.state.telemetry.series(
        db, "cluster-metrics", {"cluster.id": str(cluster_id)}, CLUSTER_SERIES, range
    )
    return result
