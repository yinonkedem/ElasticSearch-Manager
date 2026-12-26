#!/usr/bin/env bash
# Builds dist/esm-bundle-<version>.tar: everything needed to install ES Manager inside an air-gapped
# network that has Docker and Kubernetes (Tanzu) but no internet. Run it on a machine WITH internet. The portal
# connects to your PostgreSQL there, so the bundle holds one image: ES Manager's.
#   deploy/airgap/build-bundle.sh 2.0.0          (make bundle)
#   SKIP_SCAN=1 deploy/airgap/build-bundle.sh 2.0.0   # skip the SBOM / vulnerability scan
set -euo pipefail

VERSION=${1:?usage: build-bundle.sh <version>}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
NAME="esm-bundle-$VERSION"
OUT="$ROOT/dist/$NAME"
PLATFORM=linux/amd64
HELM_VERSION=${HELM_VERSION:-v4.3.1}

sha256() { if command -v sha256sum >/dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }

rm -rf "$OUT" "$ROOT/dist/$NAME.tar"
mkdir -p "$OUT"/{images,helm,values,docs,tools,sbom,scan}

echo "==> [1/5] Building esm:$VERSION for $PLATFORM"
docker buildx build --platform "$PLATFORM" --build-arg VERSION="$VERSION" \
  -f "$ROOT/deploy/docker/Dockerfile" -t "esm:$VERSION" --load "$ROOT"
docker save "esm:$VERSION" -o "$OUT/images/esm-$VERSION-amd64.tar"

echo "==> [2/5] Packaging the Helm chart and the Helm $HELM_VERSION binary (linux/amd64)"
helm package "$ROOT/deploy/helm/esm" --version "$VERSION" --app-version "$VERSION" -d "$OUT/helm" >/dev/null
helm_tgz="helm-$HELM_VERSION-linux-amd64.tar.gz"
curl -fsSL "https://get.helm.sh/$helm_tgz" -o "$OUT/tools/$helm_tgz"
expected=$(curl -fsSL "https://get.helm.sh/$helm_tgz.sha256sum" | cut -d' ' -f1)
actual=$(sha256 "$OUT/tools/$helm_tgz" | cut -d' ' -f1)
[[ "$expected" == "$actual" ]] || { echo "Helm download checksum mismatch"; exit 1; }

echo "==> [3/5] Copying install script, example values and documentation"
cp "$ROOT/deploy/airgap/install.sh" "$ROOT/README.md" "$OUT/"
cp "$ROOT/deploy/airgap/portal.example.yaml" "$OUT/values/"
cp "$ROOT/deploy/airgap/INSTALL.md" "$ROOT"/docs/*.md "$OUT/docs/"
# The portal's own help (also inside the portal, under Help): one Markdown file per article and language.
mkdir -p "$OUT/docs/help" && cp "$ROOT"/frontend/src/help/articles/*.md "$OUT/docs/help/"
# The Troubleshooting page's articles (also in the portal, under Troubleshooting).
mkdir -p "$OUT/docs/troubleshooting" && cp "$ROOT"/frontend/src/troubleshooting/articles/*.md "$OUT/docs/troubleshooting/"
mkdir -p "$OUT/es-setup" && cp "$ROOT"/deploy/es-setup/* "$OUT/es-setup/"
# The cluster report on its own, for hosts without the portal (Python 3.6+, standard library only).
mkdir -p "$OUT/tools" && cp -L "$ROOT/tools/es_index_report.py" "$OUT/tools/" && chmod 755 "$OUT/tools/es_index_report.py"
echo "$VERSION" > "$OUT/VERSION"

if [[ -z "${SKIP_SCAN:-}" ]]; then
  echo "==> [4/5] SBOM (syft) and vulnerability scan (trivy) of the esm image"
  docker run --rm -v "$OUT/images:/images:ro" anchore/syft:latest \
    "docker-archive:/images/esm-$VERSION-amd64.tar" -o spdx-json > "$OUT/sbom/esm-$VERSION.spdx.json"
  scan() {
    docker run --rm -v "$OUT/images:/images:ro" -v esm-trivy-cache:/root/.cache aquasec/trivy:latest image \
      --quiet --input "/images/esm-$VERSION-amd64.tar" --scanners vuln --severity HIGH,CRITICAL "$@"
  }
  # Trivy downloads its vulnerability database from Google's mirror; GitHub's registry is the fallback.
  scan > "$OUT/scan/esm-$VERSION-trivy.txt" \
    || scan --db-repository ghcr.io/aquasecurity/trivy-db:2 > "$OUT/scan/esm-$VERSION-trivy.txt"
else
  echo "==> [4/5] SBOM and scan skipped (SKIP_SCAN=1)"
fi

echo "==> [5/5] Checksums and archive"
(cd "$OUT" && find . -type f ! -name SHA256SUMS | sort | xargs sha256 > SHA256SUMS)
tar -cf "$ROOT/dist/$NAME.tar" -C "$ROOT/dist" "$NAME"
echo
echo "Bundle ready: dist/$NAME.tar ($(du -h "$ROOT/dist/$NAME.tar" | cut -f1))"
echo "Transfer it into the air-gap, then: tar -xf $NAME.tar && cd $NAME && ./install.sh --help"
