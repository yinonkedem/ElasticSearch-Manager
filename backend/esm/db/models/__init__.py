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
from esm.db.models.projects import FamilyAssignment, OwnershipRule, Project, ProjectMember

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
    "FamilyAssignment",
    "FamilyMappingVersion",
    "MappingBlob",
    "MappingField",
    "OwnershipRule",
    "PortalAudit",
    "Project",
    "ProjectMember",
    "User",
    "UserSession",
]
