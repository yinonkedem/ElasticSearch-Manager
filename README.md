# ES Manager

One self-hosted portal for every Elasticsearch cluster you run, built for air-gapped networks:

- **Fleet:** health, versions, licenses and capacity of every cluster in every environment.
- **Data catalog:** index patterns, mappings and index types (standard, logsdb, time_series, lookup), with history.
- **Activity:** every change and every user action, from cluster state and security audit logs.
- **Onboarding:** a request form for new teams that turns their answers into a best-practice setup.

It runs as one container image (portal, API, worker, and a collector agent for isolated network
zones) plus PostgreSQL. Telemetry history is stored in Elasticsearch.

## Status

| Milestone | Scope | State |
|---|---|---|
| M0 | Foundation: login and roles, schema, UI shell, dev stack, image, Helm chart, air-gap bundle | done |
| M1 | Cluster inventory, collectors, Fleet, Cluster detail, Catalog, change timeline | next |
| M2 | Agents for isolated zones (first air-gap release) | |
| M3–M8 | Data catalog deep dive, projects, onboarding, audit "who did what", advisor and reports, hardening | |

## Repository layout

```
backend/    Python 3.13 / FastAPI app ("esm" command: api, worker, migrate, create-admin)
frontend/   React + TypeScript UI (Ant Design), built into the image
deploy/
  docker/   Dockerfile (one image, non-root, read-only filesystem)
  helm/esm/ Helm chart (Pod Security "restricted" compliant)
  compose/  local dev stack: PostgreSQL + 4 Elasticsearch clusters + Filebeat
  airgap/   bundle builder, install script, smoke test, INSTALL.md
scripts/    dev certificates and demo data
```

## Local development

You need Docker Desktop (8 GB of memory or more is better), [uv](https://docs.astral.sh/uv/) and Node.js.
`helm` and `kind` are only needed for the Kubernetes test.

```bash
make dev-up                            # dev CA, PostgreSQL, 4 HTTPS Elasticsearch clusters, Filebeat
make seed                              # realistic demo data (safe to repeat)
cp backend/.env.example backend/.env
make migrate                           # schema + dev admin (admin / admin-dev-password)
make api                               # http://localhost:8080 (serves frontend/dist if built)
make ui                                # http://localhost:5173 with hot reload
```

The dev clusters mirror a segregated layout: test and dev are reachable by the central portal, while
prod-a and prod-b sit on an isolated network that only an agent can reach (from M2 on).

| Cluster | Version | Host port | Network |
|---|---|---|---|
| es-prod-a | 9.5.6 | 9201 | prod-net (isolated) |
| es-prod-b | 8.19.25 | 9202 | prod-net (isolated) |
| es-test | 8.19.25 | 9203 | central-net |
| es-dev | 9.5.6 | 9204 | central-net |

Every cluster uses HTTPS with the dev CA in `deploy/compose/.dev/certs/ca/ca.crt` (user `elastic`, password
`esm-dev-pass`), a 30-day trial license (Platinum features, including audit logging), and audit
logging turned on. When the trial expires, run `make dev-reset && make dev-up && make seed`.

The seed plants problems the portal must find later:

- the `status` field is a number in some `app-legacy-*` indices and text in others
- `tiny-shards` has 12 shards for 60 documents
- `events-dynamic` is close to its field limit
- `broken-ilm-000001` has an ILM error
- the test cluster is yellow
- `dev-bob` is a superuser, and he deleted an index (recorded in the audit log)
- the `orders-sync` API key never expires
- there are a denied search and failed logins

## Tests and checks

```bash
make lint                 # ruff, mypy (strict), TypeScript
make test                 # backend unit + integration (real PostgreSQL) and frontend tests
cd frontend && npm run e2e   # browser test against a running portal; fails on any request to another server
```

## Delivery into the air-gap

```bash
make image                # image for this machine, esm:dev
make k8s-test             # install the chart into kind with Pod Security "restricted" enforced
make bundle               # dist/esm-bundle-<version>.tar: linux/amd64 images, chart, helm, SBOM, scan
make airgap-smoke         # run the bundled amd64 image on a network with no internet access
```

Inside the air-gap, follow [deploy/airgap/INSTALL.md](deploy/airgap/INSTALL.md).
