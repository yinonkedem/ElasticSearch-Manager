"""The usage guide a team gets with its setup: where to write, which credentials, and good practice."""

import json
from dataclasses import dataclass, field
from typing import Any

from esm.i18n import N_, t
from esm.onboarding.form import RequestForm
from esm.onboarding.recommend import DatasetSetup

# The guide is written in the reader's language when they open it; code stays as it is.
BULK_MB = N_("5 to 15 MB")


@dataclass
class Section:
    title: str
    text: list[str] = field(default_factory=list)
    code: list[dict[str, str]] = field(default_factory=list)  # {label, language, text}


def _example(sample: str | None, timestamp_field: str) -> dict[str, Any]:
    try:
        value = json.loads(sample) if sample else None
    except ValueError:
        value = None
    if isinstance(value, dict):
        return value
    return {timestamp_field: "2026-11-17T10:00:00.000Z", "message": "..."}


def build(
    form: RequestForm,
    setups: list[DatasetSetup],
    *,
    number: str,
    cluster: str,
    url: str | None,
    keys: list[str],
    groups: list[str],
) -> list[Section]:
    project = form.project.slug
    endpoint = url or "https://<elasticsearch>:9200"
    datasets = {d.name: d for d in form.datasets}
    out: list[Section] = []

    setup = Section(
        t("Your setup"),
        [
            t(
                "Request {number}, on the cluster {cluster} ({endpoint}).",
                number=number,
                cluster=cluster,
                endpoint=endpoint,
            )
        ],
    )
    for s in setups:
        retention = datasets[s.dataset].retention_days if s.dataset in datasets else None
        if s.kind == "data_stream":
            setup.text.append(
                t(
                    "{dataset}: write to and read from the data stream {name} ({mode} mode). It rolls over "
                    "by itself and keeps data about {days} days after each rollover.",
                    dataset=s.dataset,
                    name=s.name,
                    mode=s.index_mode,
                    days=retention,
                )
            )
        else:
            setup.text.append(
                t(
                    "{dataset}: use the alias {alias} (now the index {index}) for every read and write, "
                    "never the index name: the DBA team can then reindex without changing your code.",
                    dataset=s.dataset,
                    alias=s.name,
                    index=s.first_index,
                )
            )
    out.append(setup)

    access = Section(t("Credentials"))
    for key in keys:
        access.text.append(
            t(
                "API key {key}: lets your application write. The DBA team gives it to you once, through a "
                "safe channel: keep it in your secret store, never in code or tickets. Ask for a new key "
                "before it expires.",
                key=key,
            )
            if key.endswith("-writer")
            else t(
                "API key {key}: lets your application read. The DBA team gives it to you once, through a "
                "safe channel: keep it in your secret store, never in code or tickets. Ask for a new key "
                "before it expires.",
                key=key,
            )
        )
    if groups:
        access.text.append(
            t(
                "People in these AD groups can read the data with their own AD accounts (in Kibana too, when "
                "they already have a Kibana role: ES Manager grants the data, not Kibana's apps such as "
                "Discover): {groups}.",
                groups=", ".join(groups),
            )
        )
    if not access.text:
        access.text.append(t("No credentials were requested: ask the DBA team when you need them."))
    access.code.append(
        {
            "label": t("Every request carries the key, and names your application"),
            "language": "http",
            "text": "Authorization: ApiKey <encoded key>\nX-Opaque-Id: <your application name>",
        }
    )
    out.append(access)

    for s in setups:
        dataset = datasets.get(s.dataset)
        if dataset is None:
            continue
        doc = _example(dataset.sample, dataset.timestamp_field)
        if s.kind == "data_stream":
            action: dict[str, Any] = {"create": {}}
            writing = Section(
                t("Writing {dataset}", dataset=s.dataset),
                [
                    t(
                        "Send documents in _bulk requests of about {size} (often 1,000 to 5,000 documents), "
                        "from a few parallel workers at most.",
                        size=t(BULK_MB),
                    ),
                    t(
                        "A data stream takes new documents only: use the create action, without an _id "
                        "(Elasticsearch makes one; your own _id makes writes slower)."
                    ),
                    t(
                        "Every document needs {field} as an ISO 8601 time with its time zone (or epoch "
                        "milliseconds).",
                        field=dataset.timestamp_field,
                    ),
                ],
            )
        else:
            action = {"index": {"_id": "<your id>"}}
            writing = Section(
                t("Writing {dataset}", dataset=s.dataset),
                [
                    t(
                        "Send documents in _bulk requests of about {size}. Use your own _id, so that "
                        "writing the same document again replaces it instead of adding a copy.",
                        size=t(BULK_MB),
                    ),
                    t("To change part of a document use the update action; to remove one, delete by _id."),
                ],
            )
        writing.text += [
            t(
                "When Elasticsearch answers 429 (too many requests), wait and retry the rejected documents "
                "with growing pauses (1, 2, 4... seconds). Check the errors flag of every _bulk response: a "
                "200 can still hold failed documents."
            ),
            t("Never add refresh=true or refresh=wait_for: new documents become searchable within seconds."),
        ]
        bulk = json.dumps(action) + "\n" + json.dumps(doc, ensure_ascii=False) + "\n"
        writing.code.append(
            {"label": t("bulk.ndjson (one action line, then the document)"), "language": "json", "text": bulk}
        )
        writing.code.append(
            {
                "label": t("Send it"),
                "language": "bash",
                "text": (
                    'curl --cacert ca.crt -H "Authorization: ApiKey $ES_API_KEY" '
                    f'-H "X-Opaque-Id: {project}-app" \\\n'
                    f'  -H "Content-Type: application/x-ndjson" -X POST "{endpoint}/{s.name}/_bulk" '
                    "--data-binary @bulk.ndjson"
                ),
            }
        )
        out.append(writing)

    searching = Section(
        t("Searching"),
        [
            t("Filter every search on a time range: Elasticsearch then skips whole indices."),
            t("Use filter clauses (term, range) for exact matches: they are cached and need no scoring."),
            t("Ask only for the fields you need (_source includes or fields), and keep size small."),
            t("To read many results, use a point in time with search_after, not from beyond 10,000."),
            t("Avoid wildcard queries that start with * and scripts in queries: they read every value."),
        ],
    )
    first = setups[0] if setups else None
    if first is not None:
        dataset = datasets.get(first.dataset)
        time_field = (
            "@timestamp"
            if first.kind == "data_stream"
            else (dataset.timestamp_field if dataset else "@timestamp")
        )
        query = {
            "size": 20,
            "query": {"bool": {"filter": [{"range": {time_field: {"gte": "now-1h"}}}]}},
            "sort": [{time_field: "desc"}],
        }
        searching.code.append(
            {"label": f"GET {first.name}/_search", "language": "json", "text": json.dumps(query, indent=2)}
        )
    out.append(searching)

    unlisted = {
        "strict": N_("Fields your request did not list are rejected, with the whole document."),
        "true": N_(
            "Fields your request did not list are added as they come (text as keyword), up to the field "
            "limit.",
        ),
        "false": N_("Fields your request did not list are kept in the document but not searchable."),
    }
    out.append(
        Section(
            t("Changes"),
            [
                t(unlisted.get(first.dynamic if first else "false", unlisted["false"])),
                t(
                    "For new fields, datasets, more retention or more keys, open a new request in ES "
                    "Manager and mention {number}.",
                    number=number,
                ),
            ],
        )
    )
    return out
