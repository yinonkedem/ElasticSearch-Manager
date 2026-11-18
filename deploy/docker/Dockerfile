# syntax=docker/dockerfile:1
# ES Manager: one image for every role (esm api | worker | migrate | agent).
#   Local (this machine's CPU):  make image
#   Tanzu (x86-64), from a Mac:  docker buildx build --platform linux/amd64 -f deploy/docker/Dockerfile .
# Runs as uid 10001 with a read-only root filesystem (Kubernetes Pod Security "restricted").

ARG PYTHON_IMAGE=python:3.13-slim
ARG NODE_IMAGE=node:26-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.7

FROM ${UV_IMAGE} AS uv

# ---- UI: plain static files, so build them natively on the build machine (no CPU emulation needed)
FROM --platform=$BUILDPLATFORM ${NODE_IMAGE} AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---- Python dependencies, compiled for the target CPU
FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/esm ./esm
RUN uv sync --frozen --no-dev --no-editable

# ---- Runtime: the virtualenv and the UI, nothing else (no compilers, no package managers)
FROM ${PYTHON_IMAGE}
ARG VERSION=dev
LABEL org.opencontainers.image.title="ES Manager" \
      org.opencontainers.image.description="Fleet visibility, data catalog, activity tracking and onboarding for Elasticsearch" \
      org.opencontainers.image.version="${VERSION}"
# Apply the latest Debian security fixes, and remove pip: nothing is installed at runtime, and pip
# carries old vendored copies of urllib3/msgpack/setuptools that vulnerability scanners flag.
RUN apt-get update \
    && apt-get -y upgrade \
    && apt-get clean \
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
