"""Importing this package registers every table on Base.metadata (needed by Alembic)."""

from esm.db.models.auth import User, UserSession
from esm.db.models.es import (
    DiskUsageReport,
    EsDataStream,
    EsFamily,
    EsIndex,
    EsNode,
    EsObject,
    FamilyMappingVersion,
    MappingBlob,
    MappingField,
)
from esm.db.models.inventory import ChangeEvent, Cluster, ClusterState, Collector, Environment
from esm.db.models.portal import AppSetting, PortalAudit

__all__ = [
    "AppSetting",
    "ChangeEvent",
    "Cluster",
    "ClusterState",
    "Collector",
    "DiskUsageReport",
    "Environment",
    "EsDataStream",
    "EsFamily",
    "EsIndex",
    "EsNode",
    "EsObject",
    "FamilyMappingVersion",
    "MappingBlob",
    "MappingField",
    "PortalAudit",
    "User",
    "UserSession",
]
