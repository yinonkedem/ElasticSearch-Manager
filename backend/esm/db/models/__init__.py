"""Importing this package registers every table on Base.metadata (needed by Alembic)."""

from esm.db.models.advisor import AdvisorFinding
from esm.db.models.audit import AuditPrincipal, AuditSource, PrincipalProject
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
from esm.db.models.guides import Automation, AutomationRun, Guide, GuideFile, GuideImage, GuideRevision
from esm.db.models.inventory import ChangeEvent, Cluster, ClusterScan, ClusterState, Collector, Environment
from esm.db.models.portal import AppSetting, PortalAudit
from esm.db.models.projects import FamilyAssignment, OwnershipRule, Project, ProjectMember
from esm.db.models.requests import OnboardingRequest, ProvisioningPlan, RequestActivity
from esm.db.models.runbooks import Runbook, RunbookFile, RunbookRevision, RunbookValue

__all__ = [
    "AdvisorFinding",
    "AppSetting",
    "AuditPrincipal",
    "AuditSource",
    "Automation",
    "AutomationRun",
    "ChangeEvent",
    "Cluster",
    "ClusterScan",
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
    "Guide",
    "GuideFile",
    "GuideImage",
    "GuideRevision",
    "MappingBlob",
    "MappingField",
    "OnboardingRequest",
    "OwnershipRule",
    "PortalAudit",
    "PrincipalProject",
    "Project",
    "ProjectMember",
    "ProvisioningPlan",
    "RequestActivity",
    "Runbook",
    "RunbookFile",
    "RunbookRevision",
    "RunbookValue",
    "User",
    "UserSession",
]
