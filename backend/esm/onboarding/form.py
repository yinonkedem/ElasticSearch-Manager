"""What a team tells the DBA team when it asks for Elasticsearch: the project, each dataset, and access.

Drafts may be incomplete (every field has a default); `missing` lists what must be filled in to submit.
"""

import json
import re
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from esm.i18n import t

UseCase = Literal["logs", "metrics", "traces", "events", "search", "entity", "vector"]
FieldType = Literal[
    "keyword",
    "text",
    "match_only_text",
    "wildcard",
    "long",
    "integer",
    "double",
    "float",
    "scaled_float",
    "boolean",
    "date",
    "ip",
    "geo_point",
    "object",
    "nested",
    "flattened",
    "dense_vector",
]
FieldUse = Literal[
    "filter", "search", "both", "display"
]  # exact filters and aggregations / full-text / both / shown only
TIME_BASED: frozenset[str] = frozenset({"logs", "metrics", "traces", "events"})
SLUG = r"^[a-z0-9][a-z0-9-]{0,62}$"
DATASET = r"^[a-z0-9][a-z0-9_]{0,39}$"
FIELD_PATH = r"^[A-Za-z0-9_@][A-Za-z0-9_@.\-]{0,199}$"


class RequestContact(BaseModel):
    role: Literal["lead", "technical", "on_call", "other"] = "technical"
    name: str = Field(default="", max_length=128)
    email: str | None = Field(default=None, max_length=256)
    phone: str | None = Field(default=None, max_length=64)


class ProjectSpec(BaseModel):
    slug: str = Field(default="", max_length=63)
    name: str = Field(default="", max_length=128)
    team: str | None = Field(default=None, max_length=128)
    description: str | None = Field(default=None, max_length=4000)
    contacts: list[RequestContact] = Field(default_factory=list, max_length=10)
    criticality: Literal["low", "medium", "high", "critical"] = "medium"
    classification: Literal["public", "internal", "confidential", "restricted"] = "internal"
    personal_data: bool = False
    directory_groups: list[str] = Field(default_factory=list, max_length=20)  # the team's AD groups


class FieldSpec(BaseModel):
    path: str = Field(pattern=FIELD_PATH)
    type: FieldType = "keyword"
    use: FieldUse = "filter"
    dimension: bool = False  # metrics: identifies the series (time series data streams)
    dims: int | None = Field(default=None, ge=1, le=4096)  # dense_vector


class Dataset(BaseModel):
    name: str = Field(default="", max_length=40)
    use_case: UseCase = "logs"
    description: str | None = Field(default=None, max_length=2000)
    timestamp_field: str = Field(default="@timestamp", pattern=FIELD_PATH)
    updates: bool = False  # documents are changed or deleted by id after they are written
    schema_stability: Literal["fixed", "evolving", "free"] = "evolving"
    sample: str | None = Field(default=None, max_length=100_000)  # one example document (JSON)
    fields: list[FieldSpec] = Field(default_factory=list, max_length=2000)
    ingest: Literal["application", "logstash", "beats", "kafka", "fluent_bit", "other"] = "application"
    docs_per_day: int | None = Field(default=None, ge=0, le=10**12)
    gb_per_day: float | None = Field(default=None, ge=0, le=100_000)
    avg_doc_bytes: int | None = Field(default=None, ge=1, le=100_000_000)
    peak_docs_per_second: int | None = Field(default=None, ge=0, le=10**8)
    total_docs: int | None = Field(default=None, ge=0, le=10**13)  # datasets that are not time series
    total_gb: float | None = Field(default=None, ge=0, le=1_000_000)
    retention_days: int = Field(default=30, ge=1, le=3650)
    hot_days: int | None = Field(default=None, ge=1, le=3650)
    growth_pct: int = Field(default=20, ge=0, le=1000)
    searches_per_minute: int | None = Field(default=None, ge=0, le=10**7)
    query_types: list[Literal["full_text", "filters", "aggregations", "sorting", "knn", "exports"]] = Field(
        default_factory=list
    )
    latency: Literal["interactive", "batch"] = "interactive"

    @property
    def time_based(self) -> bool:
        return self.use_case in TIME_BASED and not self.updates


class Access(BaseModel):
    writer_key: bool = True  # an API key for the application that writes
    reader_key: bool = False  # an API key for an application that reads
    reader_groups: list[str] = Field(
        default_factory=list, max_length=20
    )  # AD groups of people who read the data
    kibana: bool = False
    # A change request: make new API keys (the current ones stay valid until they are invalidated)
    new_keys: bool = False


class RetireInfo(BaseModel):
    """Why a project stops. Its data stays: only the DBA team deletes data."""

    reason: str = Field(default="", max_length=4000)
    data: str | None = Field(default=None, max_length=4000)  # what the team wants for the data


class RequestForm(BaseModel):
    version: int = 1
    project: ProjectSpec = Field(default_factory=ProjectSpec)
    datasets: list[Dataset] = Field(default_factory=list, max_length=10)
    access: Access = Field(default_factory=Access)
    target_date: date | None = None
    notes: str | None = Field(default=None, max_length=4000)
    retire: RetireInfo | None = None  # a retire request

    @field_validator("datasets")
    @classmethod
    def _unique_names(cls, datasets: list[Dataset]) -> list[Dataset]:
        names = [d.name for d in datasets if d.name]
        if len(names) != len(set(names)):
            raise ValueError(t("Each dataset needs its own name"))
        return datasets


def field_conflicts(fields: list[FieldSpec]) -> list[str]:
    """Fields listed twice, or listed under a field that holds values (only objects have sub-fields)."""
    out: list[str] = []
    seen: dict[str, FieldSpec] = {}
    for spec in fields:
        if spec.path in seen:
            out.append(t("{path} is listed twice", path=spec.path))
        seen[spec.path] = spec
    for spec in fields:
        parts = spec.path.split(".")
        for i in range(1, len(parts)):
            parent = seen.get(".".join(parts[:i]))
            if parent and parent.type not in ("object", "nested"):
                out.append(
                    t(
                        "{path} is under {path2}, which is a {type} field, not an object",
                        path=spec.path,
                        path2=parent.path,
                        type=parent.type,
                    )
                )
                break
    return out


def missing(form: RequestForm) -> list[str]:
    """What must still be filled in before the request can be submitted."""
    out: list[str] = []
    if not re.fullmatch(SLUG, form.project.slug or ""):
        out.append(t("Project short name (lowercase letters, digits and dashes)"))
    if not form.project.name:
        out.append(t("Project name"))
    if not any(c.name for c in form.project.contacts):
        out.append(t("At least one contact"))
    if not form.datasets:
        out.append(t("At least one dataset"))
    for i, dataset in enumerate(form.datasets, start=1):
        label = f"Dataset {dataset.name or i}"
        if not re.fullmatch(DATASET, dataset.name or ""):
            out.append(t("{label}: a name (lowercase letters, digits and _)", label=label))
        if not dataset.fields:
            out.append(t("{label}: its fields (paste a sample document to fill them in)", label=label))
        out.extend(f"{label}: {problem}" for problem in field_conflicts(dataset.fields)[:5])
        if (
            dataset.use_case == "metrics"
            and not dataset.updates
            and not any(f.dimension for f in dataset.fields)
        ):
            out.append(
                t(
                    "{label}: mark the fields that name a series (host, service...) as dimensions",
                    label=label,
                ),
            )
        if dataset.time_based and not (dataset.docs_per_day or dataset.gb_per_day):
            out.append(t("{label}: how much data per day", label=label))
        if not dataset.time_based and not (dataset.total_docs or dataset.total_gb):
            out.append(t("{label}: how many documents (or GB) in total", label=label))
        if dataset.sample:
            try:
                if not isinstance(json.loads(dataset.sample), dict):
                    out.append(t("{label}: the sample must be one JSON object", label=label))
            except ValueError:
                out.append(t("{label}: the sample is not valid JSON", label=label))
    return out


def missing_to_retire(form: RequestForm) -> list[str]:
    """What a retire request needs before it is sent: why the project stops."""
    return [] if form.retire and form.retire.reason.strip() else [t("Why the project stops")]
