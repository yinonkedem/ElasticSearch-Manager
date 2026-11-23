#!/usr/bin/env bash
# Installs the Helm chart into a local kind cluster whose namespace ENFORCES Pod Security "restricted" (as Tanzu
# does), with images loaded from local Docker (no registry, no pulls), on a stand-in for your PostgreSQL handed
# over the Tanzu Postgres way (deploy/test-postgres.sh: the app user Secret, an app user that does not own the
# database, TLS checked with verify-full). Then checks that the portal answers, the generated admin can sign in,
# the tables are the app user's and every connection of the portal is encrypted.
#   deploy/k8s-test.sh [image]        default image: esm:dev   (make k8s-test)
#   KEEP=1 deploy/k8s-test.sh         leave everything running afterwards
# Uses the kind context explicitly: the current kubectl context is never changed.
set -euo pipefail

IMAGE=${1:-esm:dev}
CLUSTER=esm-test
NS=esm
CTX="kind-$CLUSTER"
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PORT=18081

kubectl_() { kubectl --context "$CTX" -n "$NS" "$@"; }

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

echo "==> Loading $IMAGE (and postgres:17 for the stand-in database) into kind"
kind load docker-image "$IMAGE" postgres:17 --name "$CLUSTER" >/dev/null

echo "==> Namespace $NS enforces Pod Security 'restricted'"
if [[ "$(kubectl --context "$CTX" get namespace "$NS" -o jsonpath='{.status.phase}' 2>/dev/null)" == Terminating ]]; then
  kubectl --context "$CTX" wait --for=delete namespace/"$NS" --timeout 180s >/dev/null   # the previous run's
fi
kubectl --context "$CTX" create namespace "$NS" --dry-run=client -o yaml | kubectl --context "$CTX" apply -f - >/dev/null
kubectl --context "$CTX" label namespace "$NS" --overwrite \
  pod-security.kubernetes.io/enforce=restricted \
  pod-security.kubernetes.io/enforce-version=latest \
  pod-security.kubernetes.io/warn=restricted >/dev/null

"$ROOT/deploy/test-postgres.sh" "$CTX" "$NS"

echo "==> helm upgrade --install"
helm upgrade --install esm "$ROOT/deploy/helm/esm" --kube-context "$CTX" -n "$NS" \
  --set image.repository="${IMAGE%%:*}" --set image.tag="${IMAGE##*:}" --set image.pullPolicy=Never \
  --set postgresql.existingSecret=esm-postgres-app-user-db-secret \
  --set postgresql.sslMode=verify-full --set postgresql.caSecret=esm-postgres-tls \
  --set portal.environment=test --set portal.name=Test --set-string portal.color='#b54708' \
  --wait --timeout 8m >/dev/null
kubectl_ get pods -o wide
[[ -z "$(kubectl_ get statefulset,pvc -o name)" ]] || { echo "FAIL: the chart installed a database or a volume"; exit 1; }

echo "==> Checking the portal through a port-forward"
kubectl_ port-forward svc/esm-api "$PORT:80" >/dev/null 2>&1 &
PF_PID=$!
disown "$PF_PID"   # stopped on purpose at the end: no "Terminated" notice
for _ in $(seq 1 30); do curl -fsS "http://127.0.0.1:$PORT/readyz" >/dev/null 2>&1 && break; sleep 1; done
echo "readyz: $(curl -fsS "http://127.0.0.1:$PORT/readyz")"
curl -fsS "http://127.0.0.1:$PORT/login" | grep -q '<title>ES Manager</title>'
echo "login page: OK"
portal=$(curl -fsS "http://127.0.0.1:$PORT/api/portal")
[[ "$portal" == '{"name":"Test","environment":"test","color":"#b54708",'* ]] || { echo "FAIL: portal identity: $portal"; exit 1; }
echo "environment banner: $portal"
password=$(kubectl_ get secret esm-app -o jsonpath='{.data.ESM_BOOTSTRAP_ADMIN_PASSWORD}' | base64 -d)
status=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
  -d "{\"username\":\"admin\",\"password\":\"$password\"}" "http://127.0.0.1:$PORT/api/auth/login")
[[ "$status" == "200" ]] || { echo "FAIL: admin sign-in: HTTP $status"; exit 1; }
echo "admin sign-in: OK"

echo "==> In the database: the tables are the app user's, and the portal's connections use TLS"
psql_() { kubectl_ exec deploy/esm-postgres -- psql -U pgadmin -d esm -tAc "$1"; }
owners=$(psql_ "SELECT string_agg(DISTINCT tableowner, ',') FROM pg_tables WHERE schemaname = 'public'")
[[ "$owners" == "esm" ]] || { echo "FAIL: tables owned by '$owners'"; exit 1; }
echo "tables: $(psql_ "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'"), owned by $owners"
tls=$(psql_ "SELECT bool_and(s.ssl) FROM pg_stat_ssl s JOIN pg_stat_activity a USING (pid) WHERE a.usename = 'esm'")
[[ "$tls" == "t" ]] || { echo "FAIL: a connection of the portal is not encrypted"; exit 1; }
echo "the portal's connections: encrypted"

if [[ -z "${KEEP:-}" ]]; then
  helm uninstall esm --kube-context "$CTX" -n "$NS" >/dev/null
  kubectl --context "$CTX" delete namespace "$NS" --wait=false >/dev/null   # the stand-in database: test data only
  echo "==> Removed (the kind cluster '$CLUSTER' stays for the next run; 'kind delete cluster --name $CLUSTER' removes it)"
fi
echo "PASS: the chart runs under Pod Security 'restricted' on your PostgreSQL (the operator's Secret, an app user, TLS checked), serves the portal and signs in the admin."
