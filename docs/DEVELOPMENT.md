# Developing ES Manager

How the project is built, run locally and tested, and how a release is made. Using and installing ES Manager is
in the [README](../README.md).

## Status

| Milestone | Scope | State |
|---|---|---|
| M0 | Foundation: login and roles, schema, UI shell, dev stack, image, Helm chart, air-gap bundle | done |
| M1 | Cluster registration, collection, Fleet, Cluster detail, Data catalog, field search, Activity, charts | done |
| M2 | One portal per environment (name and color on every page), daily cleanup, scale check, first air-gap release (v0.2) | done |
| M3 | Data catalog deep dive: a page per index pattern with each field's origin (template, dynamic template, dynamic mapping), template drift, mapping history with field-level diffs, field usage, on-demand disk usage per field | done |
| M4 | Projects (teams, contacts, criticality), ownership of index patterns (_meta, rules, assignments), unowned patterns with suggested owners, project pages with credentials and growth, "My projects" for developers; sign-in with Active Directory over LDAPS, AD groups mapped to portal roles and to projects | done |
| M5 | Onboarding requests: a wizard for teams (fields from an example document, volume, retention, access), sizing and a recommended setup per cluster (data stream or index + alias, logsdb or TSDS, mapping, lifecycle, roles, API keys), DBA review with capacity fit and overrides, a conversation, then a dry run and apply (or a Dev Tools / curl script) and a check of the cluster; a usage guide for the team | done |
| M6 | Who did what: the clusters' security audit logs (Filebeat module or raw lines) read every minute; requests per user and API key, security and admin changes, refused requests and failed sign-ins; who made each change in the timeline; users and keys linked to projects | done |
| M7 | Advisor: about 35 best-practice checks every 15 minutes (shards, lifecycle, mappings, index modes, resilience, security, ownership) with fixes to run in Kibana Dev Tools, findings that open, resolve and reopen, acknowledge and suppress, rules tuned per environment, webhook and email notifications; reports: disk capacity forecast, growth, usage by project, request turnaround, all as CSV | done |
| M8 | Hardening and v1.0: 2 clusters of 10,000 indices stay responsive, v0.2 upgrades to v1.0 with its data, a backup copied off the cluster restores, image hardening, optional outbound network policy, operations guide, user guide, SBOM and scan | done: **v1.0.0** |
| M9 | Hebrew (right to left) and English, light and dark theme: every page and every sentence the server writes, chosen per person and kept in the account | done: **v1.1.0** |
| M10 | Guides for the teams and runbooks for the DBA team (Markdown with pictures, versions, import of Markdown and text files, export to another environment's portal), shown in requests by the way the data is written; automations: changes made from a few fields (AD group access like an existing role, read-only access, S3 repository, lifecycle policy, and your own) with a dry run, apply or script, and a run history | done: **v1.2.0** |
| M11 | Help built in: articles on every page for teams, viewers and the DBA team (Hebrew and English, also in the bundle as Markdown), tours that point at a page's real buttons and fields, and a help button on every page | done: **v1.3.0** |
| M12 | Change and retire requests from a project's page (a change starts from what is set up and updates only what differs; retiring ends the project's access and keeps its data), a project report of everything it has on Elasticsearch (with a delete script for the DBA team, never run by the portal), and guides imported from Word documents, kept for download | done: **v1.4.0** |
| M13 | The cluster report (from the DBA team's own report script): every index by system (the first word of its name) and pattern, with its project, health, shards, sizes, storage per month of data and measured size, the disk left before the cluster's real low watermark; Scan now (the worker collects at once), the report as one HTML page in the reader's language, systems given to projects with one rule; the script fixed and shipped on its own for hosts without the portal | done: **v1.5.0** |
| M14 | The visual guide editor: guides and runbooks written as the page shows them, with a toolbar (headings, lists, checklists, notes and warnings, code, tables, pictures, links), or in Markdown; kept as Markdown, so versions, search, export and import are unchanged | done: **v1.6.0** |
| M15 | Links between the environments' portals: each portal shows the others at the top of every page and opens them in a new tab on the same kind of page; the portals never connect to each other | done: **v1.7.0** |
| M16 | Your own PostgreSQL (for example Tanzu Postgres) instead of the bundled one: the operator's Secret read as it is, TLS checked with the instance's CA, backups with the operator, tested in kind the Tanzu way | done: **v1.8.0** |
| M17 | Your PostgreSQL only: the chart installs no database (settings in one `postgresql` section), the bundle holds one image, the kind tests run on a stand-in for Tanzu Postgres | done: **v2.0.0** |
| M18 | Runbooks and scripts from the DBA team's git repository: a .zip imported after showing what changes (versions kept, nothing deleted), topics with an option per platform (VMs, Kubernetes), steps to tick, the runbooks' variables filled in once per environment and shown in every command, scripts with the command that runs them, templates filled in for download | done: **v2.1.0** |
| M19 | The runbooks come with ES Manager: a copy of the runbooks repository in the image (`make runbooks` scans the repository and lists what is new), a new portal starts with it, an upgraded portal is offered what is new | done: **v2.3.0** |

## Repository layout

```
backend/    Python 3.13 / FastAPI app ("esm" command: api, worker, migrate, create-admin)
frontend/   React + TypeScript UI (Ant Design), built into the image
deploy/
  docker/   Dockerfile (one image, non-root, read-only filesystem)
  helm/esm/ Helm chart (Pod Security "restricted" compliant)
  compose/  local dev stack: PostgreSQL + 4 Elasticsearch clusters + Filebeat (audit logs) + OpenLDAP
            (stand-ins for your environment, on this machine only: none of it goes into the bundle)
  airgap/   bundle builder, install script, smoke test, INSTALL.md
  es-setup/ roles and settings to prepare your clusters
docs/       user guide, operations guide, release notes (also in the bundle)
scripts/    dev certificates, demo data, scale check
tools/      the standalone index report; sync_runbooks.py (the runbooks that come with ES Manager)
```

## The runbooks that come with ES Manager

`backend/esm/builtin_runbooks/` is a copy of the DBA team's runbooks repository (github.com/yinonkedem/elasticsearch):
the runbooks and the files in their folders, as **Import from git** would take them, and `SOURCE.json` (repository,
commit, commit date). Refresh it before a release, from a checkout of that repository:

```bash
git -C ../elasticsearch pull
make runbooks RUNBOOKS=../elasticsearch      # copies, then lists the new, changed and removed runbooks and files
make runbooks-check RUNBOOKS=../elasticsearch # exit 1 when the copy is out of date
```

Commit the folder with the release. Ruff, mypy and the i18n test skip it: the scripts in it are the team's own.

## Local development

You need Docker Desktop (8 GB of memory or more is better), [uv](https://docs.astral.sh/uv/) and Node.js.
`helm` and `kind` are only needed for the Kubernetes test.

```bash
make dev-up                            # dev CA, PostgreSQL, 4 HTTPS Elasticsearch clusters, Filebeat
make seed                              # realistic demo data (safe to repeat)
cp backend/.env.example backend/.env   # once; then put a key in ESM_MASTER_KEYS (command inside the file)
make run                               # http://localhost:8080 (admin / admin-dev-password); Ctrl+C stops it
```

`make run` builds the UI and starts both processes: the API (which also serves the UI) and the worker that
collects the clusters. While developing, use `make api` (restarts on code changes), `make worker` and
`make ui` (http://localhost:5173, hot reload) in separate terminals instead.

Then sign in, open **Admin → Clusters → Add cluster**, and register `https://localhost:9203` (test) or
`https://localhost:9204` (dev) with user `esm-monitor` / `esm-monitor-pass` and the dev CA below. For charts,
open **Admin → Telemetry store** and point it at `https://localhost:9204` with user `esm-telemetry` /
`esm-telemetry-pass`. `make collect CLUSTER=test` runs one collection immediately and shows what happened.

The dev clusters sit on two separate networks, like your environments: test and dev on one, prod-a and
prod-b on the other. `make run-prod` starts a second portal that manages only the prod clusters, with its
own database, the way each environment gets its own portal. Open it at http://127.0.0.1:8081: a different
host name from `localhost`, so each portal keeps its own sign-in. Register `https://localhost:9201` and
`https://localhost:9202` there, and use `https://localhost:9201` (user `esm-telemetry`) as its telemetry store.

| Cluster | Version | Host port | Network |
|---|---|---|---|
| es-prod-a | 9.5.6 | 9201 | prod-net (isolated) |
| es-prod-b | 8.19.25 | 9202 | prod-net (isolated) |
| es-test | 8.19.25 | 9203 | central-net |
| es-dev | 9.5.6 | 9204 | central-net |
| es-legacy | 7.5.2 | 9205 | central-net, only with `make dev-legacy` |

Every cluster uses HTTPS with the dev CA in `deploy/compose/.dev/certs/ca/ca.crt` (user `elastic`, password
`esm-dev-pass`), a 30-day trial license (Platinum features, including audit logging), and audit
logging turned on. When the trial expires, run `make dev-reset && make dev-up && make seed`.

`es-legacy` is the old free cluster many still run: Elasticsearch 7.5.2, basic license, no security, plain
HTTP. Register it as `http://localhost:9205` with authentication **None**. Its image is amd64 only, so on Apple
silicon it runs emulated (slower to start).

The seed plants problems the portal must find later:

- the `status` field is a number in some `app-legacy-*` indices and text in others
- `tiny-shards` has 12 shards for 60 documents
- `events-dynamic` is close to its field limit
- `broken-ilm-000001` has an ILM error
- the test cluster is yellow
- `dev-bob` is a superuser and deleted an index (recorded in the audit log)
- the `orders-sync` API key never expires
- there are a denied search and failed logins

`make seed-portal` (and `make seed-portal PORTAL=http://127.0.0.1:8081`) creates demo projects in a running
portal. Payments owns its data stream through `_meta.project` in its index template, legacy jobs, catalog and
IoT through ownership rules, and a few patterns stay unowned so you can see the suggestions. The developer
accounts `alice` (payments) and `bob` (legacy jobs), password `dev-portal-pass`, see only their own project. It
also links the two local portals to each other (the links at the top of every page). Locally, the 8080 portal
holds both the test and the dev cluster; in your networks, each environment has its own portal.

`make dev-up` also starts a stand-in for Active Directory (OpenLDAP over LDAPS on localhost:1636), and
`make seed-portal` connects the portal to it: `yoni` / `yoni-ad-pass` is in ES-DBA (portal admin), `dana` /
`dana-ad-pass` is in ES-Payments (developer of payments), and `gal` / `gal-ad-pass` is in no group (refused).
It uses OpenLDAP's attributes (uid, groupOfNames); the AD defaults in Admin → Directory (AD) are for real AD.

To have the portal assign ownership by itself, put the project's short name in `_meta.project` (or
`_meta.team`) of your index templates, as ES Manager's own provisioning does.

To try onboarding, sign in as `bob` and open **Requests → New request**: paste an example document, fill in the
volume and send it. As `admin`, pick a cluster on the **Review** tab and approve; the **Setup** tab dry runs the
plan, applies it with `elastic` / `esm-dev-pass` (shown once: the new API keys), or downloads a script. Objects
are named `logs-<project>.<dataset>-<environment>` (data streams) or `<project>-<dataset>` (alias, index
`…-v1`), with roles `<project>-writer` and `<project>-reader`, and carry `_meta.project`.

Who did what reads the clusters' audit logs, which two Filebeats ship in the dev stack: the central zone's
(test, dev) with Filebeat's `elasticsearch` module into es-dev, and the prod zone's as raw lines into prod-a, so
both formats are exercised. `make seed-portal` connects them (**Admin → Audit logs**), reading 7 days back. Then
**Activity** shows who made each change, **Who did what** the requests per user and API key, and **Audit
events** the security and admin changes, refused requests and failed sign-ins. Replaying the seeded misdeeds
(`dev-bob` deletes the oldest `app-legacy` index on prod-a) shows up in the prod portal within about 10 minutes:

```bash
cd backend && uv run python -c "import sys; sys.path.insert(0, '../scripts'); import seed_dev; seed_dev.audit_activity(seed_dev.ES('prod-a', seed_dev.CLUSTERS['prod-a']))"
```

The **Advisor** checks every cluster every 15 minutes (or **Check now**) and finds the planted problems: the
field limit of `events-dynamic`, the lifecycle error of `broken-ilm`, the yellow test cluster, `dev-bob` the
superuser and the `orders-sync` key that never expires on the main portal; `tiny-shards` and the `app-legacy`
type conflict on the prod portal. **Reports** show the disk forecast, growth, usage by project and request
turnaround. **Admin → Notifications** sends new findings to a webhook or by email (nothing is sent until it is set
up).

The sample document viewer is on for the main dev portal (`ESM_SAMPLE_VIEWER=true` in `backend/.env`) and off in
`make run-prod`, the way you would decide per environment. In an index pattern's **Sample documents** tab, read
with `esm-sample` / `esm-sample-pass` (read-only on every index).

`make evolve` then simulates a day of use, so the catalog has history to show: version 2 of the `app-legacy`
template (with a dynamic template) and a new daily index with a field nobody planned, a new field and a changed
`ignore_above` on `catalog-products-v1`, 120 more dynamic fields on `events-dynamic` (97% of its limit), and
searches for field usage. Run it after the portal has collected once; the portal shows the changes after its
next collection (mappings within 10 minutes, templates within 15, field usage within an hour).

## Tests and checks

```bash
make lint                 # ruff, mypy (strict), TypeScript
make test                 # backend unit + integration (real PostgreSQL) and frontend tests
make e2e                  # browser tests against the running portal: no request may leave it, and a cluster
                          # is added through the UI, collected by the worker, then removed
```

## Languages

Texts are written in English in the code; the English text is the key of its Hebrew translation:

- the UI: `t('...')` in `frontend/src`, Hebrew in `frontend/src/i18n/he.json`
- the server (findings, the timeline, errors...): `t("...")` / `T("...")` in `backend/esm`, Hebrew in
  `backend/esm/i18n/he.json`

`make test` fails when a text has no Hebrew, when a translation lost a `{placeholder}`, when a translation is no
longer used, or when the UI shows English without `t()`. Elasticsearch terms stay in English in Hebrew texts.

## Delivery into the air-gap

```bash
make image                # image for this machine, esm:dev
make k8s-test             # install the chart into kind with Pod Security "restricted" enforced, on a stand-in
                          # for your PostgreSQL handed over the Tanzu Postgres way (TLS checked)
make upgrade-test         # the previous release -> this version in kind, on the same stand-in
make scale-check          # 2 synthetic clusters of 10,000 indices: collection, advisor and API pages on budget
make bundle               # dist/esm-bundle-<version>.tar: the linux/amd64 image, chart, helm, docs, SBOM, scan
make airgap-smoke         # run the bundle's amd64 image on a network with no internet access
```

Inside the air-gap, follow [deploy/airgap/INSTALL.md](../deploy/airgap/INSTALL.md).

To build the image inside instead, from the source code and your own registry and mirrors: what it needs and how,
in [BUILD-WITHOUT-INTERNET.md](BUILD-WITHOUT-INTERNET.md); `make build-needs` lists the exact base images and
packages.
