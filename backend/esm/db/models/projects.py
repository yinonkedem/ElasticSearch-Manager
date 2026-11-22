"""Projects (the customer teams using the clusters), their members, and who owns which index pattern."""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from esm.db.base import Base, created_at_column


class Project(Base):
    """A team's use of Elasticsearch: who they are, how to reach them, how critical and sensitive it is."""

    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    description: Mapped[str | None] = mapped_column(Text)
    team: Mapped[str | None] = mapped_column(String(128))  # organizational unit
    criticality: Mapped[str] = mapped_column(String(16), default="medium", server_default="medium")
    classification: Mapped[str] = mapped_column(String(16), default="internal", server_default="internal")
    # [{"role": "lead" | "technical" | "on_call", "name": ..., "email": ..., "phone": ...}]
    contacts: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, server_default="[]")
    # Other names the team's objects use (in _meta, role names, index names), matched like the slug.
    aliases: Mapped[list[str]] = mapped_column(ARRAY(String(64)), default=list, server_default="{}")
    # Directory (AD) groups whose members belong to this project: each a group DN or a group name.
    directory_groups: Mapped[list[str]] = mapped_column(ARRAY(String(512)), default=list, server_default="{}")
    created_at: Mapped[datetime] = created_at_column()
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), onupdate=func.now())
    # Set when a retire request is done: access is off; the data stays until the DBA team deletes it
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    retired_by: Mapped[str | None] = mapped_column(String(128))


class ProjectMember(Base):
    """Portal users of a project: developers see their projects' index patterns and activity."""

    __tablename__ = "project_members"

    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(16), default="member", server_default="member")  # owner | member
    # manual: added by an admin; directory: from a project AD group, kept in step at each sign-in.
    source: Mapped[str] = mapped_column(String(16), default="manual", server_default="manual")


class OwnershipRule(Base):
    """An index name pattern a project owns, or a whole system (by the naming rule), on one cluster or on
    all of them."""

    __tablename__ = "ownership_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    # pattern: orders-* (matched against patterns and index names); system: orders (the first word)
    kind: Mapped[str] = mapped_column(String(16), default="pattern", server_default="pattern")
    pattern: Mapped[str] = mapped_column(String(400))
    cluster_id: Mapped[int | None] = mapped_column(ForeignKey("clusters.id", ondelete="CASCADE"))
    priority: Mapped[int] = mapped_column(Integer, default=100, server_default="100")
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = created_at_column()


class FamilyAssignment(Base):
    """An admin's decision that one index pattern belongs to a project: it wins over everything else."""

    __tablename__ = "family_assignments"

    cluster_id: Mapped[int] = mapped_column(ForeignKey("clusters.id", ondelete="CASCADE"), primary_key=True)
    family_key: Mapped[str] = mapped_column(String(400), primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    assigned_by: Mapped[str | None] = mapped_column(String(128))
    assigned_at: Mapped[datetime] = created_at_column()
