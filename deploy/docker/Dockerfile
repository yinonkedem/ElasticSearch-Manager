# ES Manager: one image for every role (esm api | worker | migrate | agent).
#   Local (this machine's CPU):  make image
#   Tanzu (x86-64), from a Mac:  docker buildx build --platform linux/amd64 -f deploy/docker/Dockerfile .
#   In a network without internet, from your own registry and mirrors: docs/BUILD-WITHOUT-INTERNET.md
# Runs as uid 10001 with a read-only root filesystem (Kubernetes Pod Security "restricted").
# No "# syntax=" line on purpose: it would make Docker download a parser image from Docker Hub.

# The 3 base images. Inside the air gap, point them at your registry (Harbor).
ARG PYTHON_IMAGE=python:3.13-slim
ARG NODE_IMAGE=node:26-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.7

FROM ${UV_IMAGE} AS uv

# ---- UI: plain static files, so build them natively on the build machine (no CPU emulation needed)
FROM --platform=$BUILDPLATFORM ${NODE_IMAGE} AS ui
# Your npm mirror, for example https://nexus.example.local/repository/npm/ (empty: registry.npmjs.org).
# The versions and checksums still come from package-lock.json.
ARG NPM_REGISTRY=
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund ${NPM_REGISTRY:+--registry=$NPM_REGISTRY}
COPY frontend/ ./
RUN npm run build

# ---- Python dependencies, compiled for the target CPU
FROM ${PYTHON_IMAGE} AS build
# Your PyPI mirror (its "simple" address), for example https://nexus.example.local/repository/pypi/simple
# (empty: pypi.org). uv.lock names files.pythonhosted.org for every file, so with a mirror the locked versions
# are exported with their checksums and installed from the mirror: the same files, or the build stops.
ARG PIP_INDEX_URL=
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY backend/pyproject.toml backend/uv.lock ./
RUN if [ -z "$PIP_INDEX_URL" ]; then \
        uv sync --frozen --no-dev --no-install-project; \
    else \
        uv export --frozen --no-dev --no-emit-project --format requirements-txt -o /tmp/requirements.txt \
        && uv venv /app/.venv \
        && VIRTUAL_ENV=/app/.venv uv pip install --index-url "$PIP_INDEX_URL" --require-hashes \
           -r /tmp/requirements.txt; \
    fi
COPY backend/esm ./esm
# ES Manager itself; building it needs hatchling (and its few dependencies) from the index.
RUN if [ -z "$PIP_INDEX_URL" ]; then \
        uv sync --frozen --no-dev --no-editable; \
    else \
        VIRTUAL_ENV=/app/.venv uv pip install --index-url "$PIP_INDEX_URL" --no-deps .; \
    fi

# ---- Runtime: the virtualenv and the UI, nothing else (no compilers, no package managers)
FROM ${PYTHON_IMAGE}
ARG VERSION=dev
# Your Debian mirror, for example http://nexus.example.local/repository (it must serve debian and
# debian-security under it, as deb.debian.org does). APT_UPGRADE=0 skips the security updates.
ARG APT_MIRROR=
ARG APT_UPGRADE=1
LABEL org.opencontainers.image.title="ES Manager" \
      org.opencontainers.image.description="Fleet visibility, data catalog, activity tracking and onboarding for Elasticsearch" \
      org.opencontainers.image.version="${VERSION}"
# Apply the latest Debian security fixes, and remove pip: nothing is installed at runtime, and pip
# carries old vendored copies of urllib3/msgpack/setuptools that vulnerability scanners flag.
RUN if [ -n "$APT_MIRROR" ]; then sed -i "s|http://deb.debian.org|$APT_MIRROR|g" /etc/apt/sources.list.d/debian.sources; fi \
    && if [ "$APT_UPGRADE" = 1 ]; then apt-get update && apt-get -y upgrade && apt-get clean; fi \
    && rm -rf /var/lib/apt/lists/* \
       /usr/local/lib/python3.13/site-packages/pip /usr/local/lib/python3.13/site-packages/pip-*.dist-info \
       /usr/local/lib/python3.13/ensurepip /usr/local/bin/pip* \
    && groupadd --gid 10001 esm \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin esm \
    # No set-user-id programs (su, mount, passwd...): nothing in the image can raise its privileges, also where
    # the container runs without Kubernetes' allowPrivilegeEscalation: false (plain Docker).
    && find / -xdev -type f -perm /6000 -exec chmod a-s {} +
COPY --from=build /app/.venv /app/.venv
COPY --from=ui /ui/dist /app/ui
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ESM_STATIC_DIR=/app/ui
USER 10001:10001
EXPOSE 8080
ENTRYPOINT ["esm"]
CMD ["api"]
