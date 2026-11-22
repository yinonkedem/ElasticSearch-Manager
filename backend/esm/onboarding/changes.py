"""What a change request changes, compared with the project's current setup: shown to the team and the DBA
team before anything is set up."""

from dataclasses import asdict, dataclass
from typing import Any

from esm.onboarding.form import Dataset, RequestForm

PROJECT_KEYS = (
    "name",
    "team",
    "description",
    "criticality",
    "classification",
    "personal_data",
    "directory_groups",
    "contacts",
)
DATASET_KEYS = (
    "use_case",
    "description",
    "timestamp_field",
    "updates",
    "schema_stability",
    "ingest",
    "docs_per_day",
    "gb_per_day",
    "peak_docs_per_second",
    "total_docs",
    "total_gb",
    "retention_days",
    "hot_days",
    "growth_pct",
    "searches_per_minute",
    "query_types",
    "latency",
)
ACCESS_KEYS = ("writer_key", "reader_key", "kibana", "reader_groups", "new_keys")


@dataclass
class Change:
    scope: str  # project | dataset | access
    key: str  # the answer that changed; "dataset" for a whole dataset, "field" for one of its fields
    change: str  # added | removed | changed
    dataset: str | None = None
    before: Any = None
    after: Any = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _value(value: Any) -> Any:
    if isinstance(value, list):
        return [_value(v) for v in value]
    if hasattr(value, "model_dump"):
        return value.model_dump(exclude_none=True)
    return value


def _contacts(form: RequestForm) -> list[str]:
    return [
        " · ".join(filter(None, [c.role, c.name, c.email, c.phone])) for c in form.project.contacts if c.name
    ]


def _field(spec: Any) -> str:
    extra = " (dimension)" if spec.dimension else ""
    return f"{spec.type}, {spec.use}{extra}"


def _dataset_changes(before: Dataset, after: Dataset) -> list[Change]:
    out: list[Change] = []
    for key in DATASET_KEYS:
        old, new = _value(getattr(before, key)), _value(getattr(after, key))
        if old != new:
            out.append(Change("dataset", key, "changed", after.name, old, new))
    fields_before = {f.path: f for f in before.fields}
    fields_after = {f.path: f for f in after.fields}
    for path, spec in fields_after.items():
        if path not in fields_before:
            out.append(Change("dataset", "field", "added", after.name, None, f"{path}: {_field(spec)}"))
        elif _field(spec) != _field(fields_before[path]):
            out.append(
                Change(
                    "dataset",
                    "field",
                    "changed",
                    after.name,
                    f"{path}: {_field(fields_before[path])}",
                    f"{path}: {_field(spec)}",
                )
            )
    for path, spec in fields_before.items():
        if path not in fields_after:
            out.append(Change("dataset", "field", "removed", after.name, f"{path}: {_field(spec)}", None))
    return out


def form_changes(before: RequestForm, after: RequestForm) -> list[Change]:
    """Every answer that differs, in the order of the request's steps."""
    out: list[Change] = []
    for key in PROJECT_KEYS:
        if key == "contacts":
            old, new = _contacts(before), _contacts(after)
        else:
            old, new = _value(getattr(before.project, key)), _value(getattr(after.project, key))
        if old != new:
            out.append(Change("project", key, "changed", None, old, new))
    datasets_before = {d.name: d for d in before.datasets}
    for dataset in after.datasets:
        if dataset.name not in datasets_before:
            out.append(Change("dataset", "dataset", "added", dataset.name, None, dataset.name))
        else:
            out.extend(_dataset_changes(datasets_before[dataset.name], dataset))
    names = {d.name for d in after.datasets}
    out.extend(
        Change("dataset", "dataset", "removed", name, name, None)
        for name in datasets_before
        if name not in names
    )
    for key in ACCESS_KEYS:
        old, new = _value(getattr(before.access, key)), _value(getattr(after.access, key))
        if old != new:
            out.append(Change("access", key, "changed", None, old, new))
    return out
