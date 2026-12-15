# Building the image without internet

The usual way is to build the image outside, with internet, and carry it in: `make bundle` puts it in
`esm-bundle-<version>.tar` ([Delivery into the air-gap](DEVELOPMENT.md#delivery-into-the-air-gap)). This page is
for building the image **inside** a network without internet, from the source code.

## What the build downloads

Building `deploy/docker/Dockerfile` downloads things at four points. Inside, each must come from somewhere in your
network:

| What | From, on the internet | Inside, from | How many |
|---|---|---|---|
| 3 base images: `python:3.13-slim`, `node:26-slim`, `ghcr.io/astral-sh/uv:0.13.7` | Docker Hub, GitHub | Your registry (Harbor) | 3 |
| The website's packages (React, antd, TypeScript, Vite...) | registry.npmjs.org | An **npm mirror** | about 290 |
| The Python packages (FastAPI, SQLAlchemy, asyncpg, cryptography...) | pypi.org | A **PyPI mirror** | about 40 |
| Debian security updates for the image | deb.debian.org | A **Debian mirror**, or none: skip them | (all) |

A **mirror** is a server inside that holds copies of packages and answers like the public one. They usually come
from one product that also does the other kinds: **Sonatype Nexus Repository** or **JFrog Artifactory** (both
can hold npm, PyPI, Debian and Docker images). Harbor holds images only, so it covers the first line but not the
others.

## What you need inside

1. **A Linux x86-64 machine with Docker** (version 23 or later, which builds with BuildKit). x86-64 because
   Tanzu runs on it: build on the same kind of CPU and no emulation is needed. A RHEL VM is fine.
2. **The source code** of ES Manager: a copy of the git repository (a clone or a .zip), carried in.
3. **The 3 base images in your registry**, for example `harbor.example.local/library/python:3.13-slim`. Carry
   them in once with `docker save` and `docker load`, then `docker push`.
4. **An npm mirror and a PyPI mirror** with the exact versions this version of ES Manager uses. A mirror that
   proxies the public one (on a machine that may reach the internet) has them all; one that holds only uploaded
   files needs each file uploaded: see [What exactly](#what-exactly).
5. **Optionally a Debian mirror**, for the security updates. Without one, build with `APT_UPGRADE=0`: the image
   then has the updates its base image came with, so use a recent base image.

Not needed for the image: Helm, the scanners (syft, trivy) or internet access to run the portal. Those are for
`make bundle` and the install.

## Finding out what you have

Ask the team that runs Harbor whether there is also a Nexus or Artifactory, and the addresses of its npm, PyPI and
Debian repositories. To check an address yourself from the build machine:

```bash
# PyPI: a list of fastapi files means it works
curl -s https://nexus.example.local/repository/pypi/simple/fastapi/ | head
# npm: a version number means it works
curl -s https://nexus.example.local/repository/npm/react | head -c 300
# Debian: a Release file means it works
curl -s http://nexus.example.local/repository/debian/dists/trixie/Release | head -5
# Base images
docker pull harbor.example.local/library/python:3.13-slim
```

## Build

From the top folder of the source code, with your own addresses:

```bash
docker build -f deploy/docker/Dockerfile -t esm:2.3.1 \
  --build-arg VERSION=2.3.1 \
  --build-arg PYTHON_IMAGE=harbor.example.local/library/python:3.13-slim \
  --build-arg NODE_IMAGE=harbor.example.local/library/node:26-slim \
  --build-arg UV_IMAGE=harbor.example.local/astral-sh/uv:0.13.7 \
  --build-arg NPM_REGISTRY=https://nexus.example.local/repository/npm/ \
  --build-arg PIP_INDEX_URL=https://nexus.example.local/repository/pypi/simple \
  --build-arg APT_MIRROR=http://nexus.example.local/repository \
  .
```

| Setting | What it is | Left out |
|---|---|---|
| `PYTHON_IMAGE`, `NODE_IMAGE`, `UV_IMAGE` | The base images in your registry | Docker Hub and GitHub |
| `NPM_REGISTRY` | Your npm mirror | registry.npmjs.org |
| `PIP_INDEX_URL` | Your PyPI mirror, its `simple` address | pypi.org |
| `APT_MIRROR` | Your Debian mirror: it replaces `http://deb.debian.org`, so it must serve `debian` and `debian-security` under it | deb.debian.org |
| `APT_UPGRADE=0` | Skip the Debian security updates | they are applied |

Then push the image to your registry and install it as from a bundle
([INSTALL.md](../deploy/airgap/INSTALL.md)), with the chart from the source code (`deploy/helm/esm`).

**The same packages as outside.** The versions are fixed by `frontend/package-lock.json` and
`backend/uv.lock`, each with its checksum. npm and uv check every file against them, so a mirror that hands out a
different file stops the build instead of giving you a different image.

**If the build stops on certificates:** your mirrors use your organization's certificate authority, and the base
images do not know it. Add it with a few lines in the Dockerfile (copy the CA file in and point
`NODE_EXTRA_CA_CERTS` and `SSL_CERT_FILE` at it), or use `http://` addresses inside.

## What exactly

`make build-needs` (or `deploy/airgap/build-needs.sh`) writes the exact lists for this version into
`dist/build-needs-<version>/`, with no internet needed:

| File | What |
|---|---|
| `base-images.txt` | the 3 base images |
| `npm-packages.txt` | every npm package and version, also the build tools and the Linux x86-64 builds of the packages that come per platform |
| `python-packages.txt` | every Python package and version |
| `python-build-packages.txt` | 5 more, to build ES Manager's own package (hatchling and what it needs) |

For a mirror that holds only uploaded files, download the files outside, carry them in and upload them. The Python
files must be the Linux x86-64 builds for Python 3.13 (on a machine with internet and pip):

```bash
pip download --dest wheels --only-binary=:all: --python-version 3.13 \
  --platform manylinux_2_28_x86_64 --platform manylinux2014_x86_64 \
  -r python-packages.txt -r python-build-packages.txt
```

A new version of ES Manager can need new versions: run `make build-needs` again and compare the lists.

## Without mirrors

With only Harbor inside, there is nowhere for the npm and Python packages to come from. Then the simplest is the
usual way: build outside and carry the image in, in the bundle. It holds a software bill of materials and a
vulnerability scan of the image, for your security review.
