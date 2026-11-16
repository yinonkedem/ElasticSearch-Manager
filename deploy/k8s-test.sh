#!/usr/bin/env bash
# Installs the Helm chart into a local kind cluster whose namespace ENFORCES Pod Security "restricted"
# (as Tanzu does), using images loaded from local Docker (no registry, no pulls), then checks that the
# portal answers and the generated admin can sign in.
#   deploy/k8s-test.sh [image]        default image: esm:dev   (make k8s-test)
#   KEEP=1 deploy/k8s-test.sh         leave the release running afterwards
set -euo pipefail

IMAGE=${1:-esm:dev}
PG_IMAGE=postgres:17
CLUSTER=esm-test
NS=esm
CTX="kind-$CLUSTER"
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PORT=18081

kubectl_() { kubectl --context "$CTX" "$@"; }

cleanup() {
  [[ -n "${PF_PID:-}" ]] && kill "$PF_PID" 2>/dev/null || true
}
trap cleanup EXIT

if ! kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  previous=$(kubectl config current-context 2>/dev/null || true)
  kind create cluster --name "$CLUSTER" --wait 180s
  # kind switches the current kubectl context; put back exactly what the user had (even "none").
  if [[ -n "$previous" ]]; then
    kubectl config use-context "$previous" >/dev/null
  else
    kubectl config unset current-context >/dev/null
  fi
fi

echo "==> Loading $IMAGE and $PG_IMAGE into kind"
kind load docker-image "$IMAGE" "$PG_IMAGE" --name "$CLUSTER"

echo "==> Namespace $NS enforces Pod Security 'restricted'"
kubectl_ create namespace "$NS" --dry-run=client -o yaml | kubectl_ apply -f - >/dev/null
kubectl_ label namespace "$NS" --overwrite \
  pod-security.kubernetes.io/enforce=restricted \
  pod-security.kubernetes.io/enforce-version=latest \
  pod-security.kubernetes.io/warn=restricted >/dev/null

echo "==> helm upgrade --install"
helm upgrade --install esm "$ROOT/deploy/helm/esm" --kube-context "$CTX" -n "$NS" \
  --set image.repository="${IMAGE%%:*}" --set image.tag="${IMAGE##*:}" --set image.pullPolicy=Never \
  --set postgresql.image.pullPolicy=Never \
  --set postgresql.size=2Gi --set postgresql.backup.size=2Gi \
  --set portal.environment=test --set portal.name=Test --set-string portal.color='#b54708' \
  --wait --timeout 8m

kubectl_ -n "$NS" get pods -o wide

echo "==> Checking the portal through a port-forward"
kubectl_ -n "$NS" port-forward svc/esm-api "$PORT:80" >/dev/null 2>&1 &
PF_PID=$!
for _ in $(seq 1 30); do curl -fsS "http://127.0.0.1:$PORT/readyz" >/dev/null 2>&1 && break; sleep 1; done
echo "readyz: $(curl -fsS "http://127.0.0.1:$PORT/readyz")"
curl -fsS "http://127.0.0.1:$PORT/login" | grep -q '<title>ES Manager</title>'
echo "login page: OK"
portal=$(curl -fsS "http://127.0.0.1:$PORT/api/portal")
[[ "$portal" == '{"name":"Test","environment":"test","color":"#b54708",'* ]] || { echo "wrong portal identity: $portal"; exit 1; }
echo "environment banner: $portal"

password=$(kubectl_ -n "$NS" get secret esm-app -o jsonpath='{.data.ESM_BOOTSTRAP_ADMIN_PASSWORD}' | base64 -d)
status=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
  -d "{\"username\":\"admin\",\"password\":\"$password\"}" "http://127.0.0.1:$PORT/api/auth/login")
[[ "$status" == "200" ]] || { echo "admin sign-in failed: HTTP $status"; exit 1; }
echo "admin sign-in: OK"

echo "==> Taking a database backup now (instead of waiting for the daily run)"
kubectl_ -n "$NS" exec esm-postgresql-0 -c backup -- sh /scripts/backup.sh now
kubectl_ -n "$NS" logs esm-postgresql-0 -c backup | head -1

if [[ -z "${KEEP:-}" ]]; then
  helm uninstall esm --kube-context "$CTX" -n "$NS" >/dev/null
  kubectl_ -n "$NS" delete pvc --all >/dev/null   # test data only
  echo "==> Uninstalled (the kind cluster '$CLUSTER' stays for the next run; 'kind delete cluster --name $CLUSTER' removes it)"
fi
echo "PASS: the chart runs under Pod Security 'restricted', serves the portal and signs in the admin."
