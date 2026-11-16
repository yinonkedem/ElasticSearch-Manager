#!/usr/bin/env bash
# Installs or upgrades the ES Manager portal of one environment from this bundle. Run it inside that
# environment's network on a Linux host that has docker (logged in to your registry) and kubectl access to
# the environment's Kubernetes cluster. Repeat in every environment with that environment's values file.
set -euo pipefail
cd "$(dirname "$0")"

usage() {
  cat <<'EOF'
Usage: ./install.sh --registry <registry/project> [options]

  --registry REG     Where Kubernetes pulls images from, e.g. harbor.example.local/esm  (required)
  --namespace NS     Kubernetes namespace (default: esm)
  --release NAME     Helm release name (default: esm)
  --values FILE      This environment's values file (start from values/portal.example.yaml)
  --skip-push        Images are already in the registry; only run Helm
  -h, --help         Show this help

Steps: verify checksums -> docker load -> docker tag + push -> helm upgrade --install --wait
EOF
}

REGISTRY="" NAMESPACE=esm RELEASE=esm VALUES="" SKIP_PUSH=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --registry) REGISTRY=${2%/}; shift 2 ;;
    --namespace) NAMESPACE=$2; shift 2 ;;
    --release) RELEASE=$2; shift 2 ;;
    --values) VALUES=$2; shift 2 ;;
    --skip-push) SKIP_PUSH=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1"; usage; exit 2 ;;
  esac
done
[[ -n "$REGISTRY" ]] || { usage; exit 2; }
[[ -z "$VALUES" || -f "$VALUES" ]] || { echo "Values file not found: $VALUES"; exit 2; }

VERSION=$(cat VERSION)

echo "==> Verifying bundle checksums"
if command -v sha256sum >/dev/null; then sha256sum --quiet -c SHA256SUMS; else shasum -a 256 -c SHA256SUMS >/dev/null; fi

HELM=helm
if ! command -v helm >/dev/null; then
  echo "==> helm not found on this host; using the bundled binary"
  mkdir -p .tools && tar -xzf tools/helm-*-linux-amd64.tar.gz -C .tools
  HELM="$PWD/.tools/linux-amd64/helm"
fi

if [[ -z "$SKIP_PUSH" ]]; then
  echo "==> Loading images"
  for archive in images/*.tar; do docker load -i "$archive"; done
  echo "==> Pushing to $REGISTRY"
  for image in "esm:$VERSION" "postgres:17"; do
    docker tag "$image" "$REGISTRY/$image"
    docker push "$REGISTRY/$image"
  done
fi

echo "==> Installing release '$RELEASE' in namespace '$NAMESPACE'"
"$HELM" upgrade --install "$RELEASE" "helm/esm-$VERSION.tgz" \
  --namespace "$NAMESPACE" --create-namespace \
  --set image.registry="$REGISTRY" --set postgresql.image.registry="$REGISTRY" \
  ${VALUES:+--values "$VALUES"} \
  --wait --timeout 10m

echo
"$HELM" status "$RELEASE" --namespace "$NAMESPACE" --show-desc | sed -n '/^NOTES:/,$p'
