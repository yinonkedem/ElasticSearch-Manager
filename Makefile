# ES Manager developer commands. Run `make help` for the list.
SHELL := /bin/bash
.DEFAULT_GOAL := help

VERSION   ?= $(shell cat VERSION)
COMPOSE   := docker compose -f deploy/compose/dev.yml
DEV_CERTS := deploy/compose/.dev/certs
ES_HOSTS  := es-prod-a es-prod-b es-test es-dev
UV        := uv --project backend
IMAGE     ?= esm

help: ## Show this help
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

# ---------- local dev stack ----------
dev-certs: ## Create the dev CA and node certificates (once)
	$(UV) run python scripts/dev_certs.py $(DEV_CERTS) $(ES_HOSTS) ldap

dev-db: ## Start only PostgreSQL (enough for backend tests)
	$(COMPOSE) up -d --wait postgres

dev-up: dev-certs ## Start PostgreSQL, 4 Elasticsearch clusters, 2 Filebeats (audit logs) and the AD stand-in
	$(COMPOSE) up -d --wait

dev-legacy: ## Also start es-legacy: Elasticsearch 7.5, basic license, no security, http://localhost:9205
	$(COMPOSE) --profile legacy up -d --wait es-legacy

dev-down: ## Stop the dev stack (keeps data)
	$(COMPOSE) --profile legacy down

dev-reset: ## Delete the dev stack and all its data (e.g. when the 30-day trial license expires)
	$(COMPOSE) --profile legacy down -v

seed: ## Load realistic demo data into the 4 dev clusters
	$(UV) run python scripts/seed_dev.py

evolve: ## Simulate a day of changes on the dev clusters: template v2, mapping changes, new fields, searches
	$(UV) run python scripts/seed_dev.py --evolve

seed-portal: ## Demo projects, rules and developer accounts in a running portal (PORTAL=http://localhost:8080)
	$(UV) run python scripts/seed_portal.py --url $(or $(PORTAL),http://localhost:8080)

# ---------- run ----------
run: ## Start the portal on http://localhost:8080: builds the UI, then runs the API and the worker (Ctrl+C stops both)
	cd frontend && npm run build
	cd backend && uv run esm migrate && (uv run esm api & uv run esm worker & wait)

run-prod: ## Start a second portal, for the prod clusters only, on http://127.0.0.1:8081 (own database)
	cd frontend && npm run build
	@$(COMPOSE) exec -T postgres psql -U esm -d esm -tAc "SELECT 1 FROM pg_database WHERE datname = 'esm_prod'" \
		| grep -q 1 || $(COMPOSE) exec -T postgres createdb -U esm esm_prod
	cd backend && export ESM_DATABASE_URL=postgresql+asyncpg://esm:esm@localhost:5432/esm_prod ESM_PORT=8081 \
		ESM_PORTAL_ENVIRONMENT=prod ESM_PORTAL_NAME=Production ESM_PORTAL_COLOR='#b42318' ESM_SAMPLE_VIEWER=false \
		ESM_HEARTBEAT_FILE=/tmp/esm-heartbeat-prod && uv run esm migrate && (uv run esm api & uv run esm worker & wait)

migrate: ## Apply database migrations (creates the dev admin from backend/.env)
	cd backend && uv run esm migrate

api: ## Run the API with auto-reload on http://localhost:8080
	cd backend && uv run esm api --reload

worker: ## Run the background worker (collects every registered cluster, writes telemetry)
	cd backend && uv run esm worker

collect: ## Collect one cluster right now and show what each job did: make collect CLUSTER=test
	cd backend && uv run esm collect-once --cluster $(CLUSTER)

e2e: ## Browser tests against the running portal (needs make api + make worker + dev stack)
	cd frontend && npx playwright test

ui: ## Run the UI dev server on http://localhost:5173 (proxies /api to :8080)
	cd frontend && npm run dev

# ---------- runbooks ----------
runbooks: ## Scan the runbooks repository and copy its runbooks into ES Manager: make runbooks RUNBOOKS=../elasticsearch
	$(UV) run python tools/sync_runbooks.py $(or $(RUNBOOKS),../elasticsearch)

runbooks-check: ## Is the copy of the runbooks up to date? (exit 1 if not): make runbooks-check RUNBOOKS=../elasticsearch
	$(UV) run python tools/sync_runbooks.py --check $(or $(RUNBOOKS),../elasticsearch)

# ---------- quality ----------
lint: ## Ruff + mypy + TypeScript checks
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy esm
	cd frontend && npm run typecheck

test: test-backend test-frontend ## All automated tests

test-backend: dev-db ## Backend unit + integration tests
	cd backend && uv run pytest -q

test-frontend: ## Frontend unit tests
	cd frontend && npm test

openapi: ## Regenerate the typed UI client from the API schema
	cd backend && uv run esm export-openapi ../frontend/src/api/openapi.json
	cd frontend && npm run gen:api

# ---------- images & delivery ----------
image: ## Build the image for this machine (arm64 on Apple Silicon) as esm:dev
	docker build -f deploy/docker/Dockerfile -t $(IMAGE):dev .

k8s-test: image ## Install the chart into kind (Pod Security "restricted") on a stand-in for your Tanzu Postgres
	deploy/k8s-test.sh $(IMAGE):dev

upgrade-test: ## Upgrade v1.8.0 -> this checkout in kind, on the same stand-in for your PostgreSQL
	deploy/upgrade-test.sh

scale-check: ## Collection, advisor and API pages with 2 synthetic clusters of 10,000 indices (dev PostgreSQL)
	$(UV) run python scripts/scale_check.py --indices 10000 --clusters 2

build-needs: ## List what building the image downloads (base images, npm and Python packages) into dist/
	deploy/airgap/build-needs.sh

bundle: ## Build the air-gap bundle (linux/amd64) into dist/
	deploy/airgap/build-bundle.sh $(VERSION)

airgap-smoke: ## Run the bundle's amd64 image with no internet access and check it serves the portal
	deploy/airgap/smoke-test.sh $(VERSION)

.PHONY: help dev-certs dev-db dev-up dev-legacy dev-down dev-reset seed evolve seed-portal run run-prod migrate api worker collect e2e ui lint test test-backend \
        test-frontend openapi image k8s-test upgrade-test scale-check build-needs bundle airgap-smoke
