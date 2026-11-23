#!/usr/bin/env bash
# Installs the chart into the local kind cluster with YOUR OWN PostgreSQL instead of the bundled one, the way a
# Tanzu Postgres instance hands it over: the app user Secret (<instance>-app-user-db-secret: host, port, database,
# username, password), an app user that may create tables but does not own the database, and TLS that is
# required and checked (verify-full, against the instance's CA). Pod Security "restricted" is enforced.
#   deploy/k8s-test-own-db.sh [image]        default image: esm:dev   (make k8s-test-own-db)
#   KEEP=1 deploy/k8s-test-own-db.sh         leave everything running afterwards
# Uses the kind context explicitly: the current kubectl context is never changed.
set -euo pipefail

IMAGE=${1:-esm:dev}
PG_IMAGE=postgres:17
CLUSTER=esm-test
NS=esm-own-db
INSTANCE=esm-postgres
CTX="kind-$CLUSTER"
ROOT=$(cd "$(dirname "$0")/.." && pwd)
PORT=18083
WORK=$(mktemp -d)

kubectl_() { kubectl --context "$CTX" -n "$NS" "$@"; }
cleanup() {
  [[ -n "${PF_PID:-}" ]] && kill "$PF_PID" 2>/dev/null || true
  rm -rf "$WORK"
}
trap cleanup EXIT

kind get clusters 2>/dev/null | grep -qx "$CLUSTER" || { echo "no kind cluster $CLUSTER: run make k8s-test first"; exit 1; }
echo "==> Loading $IMAGE and $PG_IMAGE into kind"
kind load docker-image "$IMAGE" "$PG_IMAGE" --name "$CLUSTER" >/dev/null

kubectl --context "$CTX" create namespace "$NS" --dry-run=client -o yaml | kubectl --context "$CTX" apply -f - >/dev/null
kubectl --context "$CTX" label namespace "$NS" --overwrite pod-security.kubernetes.io/enforce=restricted \
  pod-security.kubernetes.io/enforce-version=latest >/dev/null

echo "==> The instance's CA and certificate (as Tanzu Postgres keeps them: ca.crt, tls.crt, tls.key)"
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=esm-test-postgres-ca" \
  -keyout "$WORK/ca.key" -out "$WORK/ca.crt" 2>/dev/null
openssl req -newkey rsa:2048 -nodes -subj "/CN=$INSTANCE" -keyout "$WORK/tls.key" -out "$WORK/tls.csr" 2>/dev/null
printf 'subjectAltName=DNS:%s,DNS:%s.%s.svc,DNS:%s.%s.svc.cluster.local\n' "$INSTANCE" "$INSTANCE" "$NS" "$INSTANCE" "$NS" \
  > "$WORK/san.ext"
openssl x509 -req -in "$WORK/tls.csr" -CA "$WORK/ca.crt" -CAkey "$WORK/ca.key" -CAcreateserial -days 2 \
  -extfile "$WORK/san.ext" -out "$WORK/tls.crt" 2>/dev/null
kubectl_ create secret generic "$INSTANCE-tls" --from-file="$WORK/ca.crt" --from-file="$WORK/tls.crt" \
  --from-file="$WORK/tls.key" --dry-run=client -o yaml | kubectl_ apply -f - >/dev/null

echo "==> The app user Secret, with Tanzu Postgres' keys"
password="$(openssl rand -base64 18)/&@:%"   # characters an address must escape
kubectl_ create secret generic "$INSTANCE-app-user-db-secret" --from-literal=host="$INSTANCE" \
  --from-literal=port=5432 --from-literal=database=esm --from-literal=username=esm \
  --from-literal=password="$password" --dry-run=client -o yaml | kubectl_ apply -f - >/dev/null

echo "==> The instance: PostgreSQL 17, TLS only, the database owned by pgadmin"
kubectl_ apply -f - >/dev/null <<EOF
apiVersion: v1
kind: ConfigMap
metadata: { name: $INSTANCE-config }
data:
  pg_hba.conf: |
    local   all all trust
    hostssl all all all scram-sha-256
  # Like Tanzu Postgres' app user: may create and change tables in the database, does not own it.
  app-user.sh: |
    psql -v ON_ERROR_STOP=1 -U "\$POSTGRES_USER" -d "\$POSTGRES_DB" \
      -v password="\$APP_PASSWORD" <<'SQL'
    CREATE ROLE esm LOGIN PASSWORD :'password';
    GRANT CONNECT ON DATABASE esm TO esm;
    GRANT USAGE, CREATE ON SCHEMA public TO esm;
    SQL
---
apiVersion: apps/v1
kind: Deployment
metadata: { name: $INSTANCE }
spec:
  replicas: 1
  selector: { matchLabels: { app: $INSTANCE } }
  template:
    metadata: { labels: { app: $INSTANCE } }
    spec:
      automountServiceAccountToken: false
      securityContext:
        { runAsNonRoot: true, runAsUser: 999, runAsGroup: 999, fsGroup: 999, seccompProfile: { type: RuntimeDefault } }
      containers:
        - name: postgres
          image: $PG_IMAGE
          imagePullPolicy: Never
          args: ["-c", "ssl=on", "-c", "ssl_cert_file=/tls/tls.crt", "-c", "ssl_key_file=/tls/tls.key",
                 "-c", "hba_file=/config/pg_hba.conf"]
          env:
            - { name: POSTGRES_DB, value: esm }
            - { name: POSTGRES_USER, value: pgadmin }
            - { name: POSTGRES_PASSWORD, value: pgadmin-test-password }
            - { name: PGDATA, value: /var/lib/postgresql/data/pgdata }
            - name: APP_PASSWORD
              valueFrom: { secretKeyRef: { name: $INSTANCE-app-user-db-secret, key: password } }
          ports: [{ containerPort: 5432 }]
          readinessProbe:
            exec: { command: ["pg_isready", "-h", "127.0.0.1", "-U", "pgadmin", "-d", "esm"] }
            periodSeconds: 3
          securityContext:
            { allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: { drop: ["ALL"] } }
          volumeMounts:
            - { name: data, mountPath: /var/lib/postgresql/data }
            - { name: run, mountPath: /var/run/postgresql }
            - { name: tmp, mountPath: /tmp }
            - { name: tls, mountPath: /tls, readOnly: true }
            - { name: config, mountPath: /config, readOnly: true }
            - { name: config, mountPath: /docker-entrypoint-initdb.d/app-user.sh, subPath: app-user.sh, readOnly: true }
      volumes:
        - { name: data, emptyDir: {} }
        - { name: run, emptyDir: {} }
        - { name: tmp, emptyDir: {} }
        - { name: tls, secret: { secretName: $INSTANCE-tls, defaultMode: 0640, items: [{ key: tls.crt, path: tls.crt }, { key: tls.key, path: tls.key }] } }
        - { name: config, configMap: { name: $INSTANCE-config } }
---
apiVersion: v1
kind: Service
metadata: { name: $INSTANCE }
spec:
  selector: { app: $INSTANCE }
  ports: [{ port: 5432, targetPort: 5432 }]
EOF
kubectl_ rollout status deploy/"$INSTANCE" --timeout 180s >/dev/null

echo "==> helm upgrade --install, with your own PostgreSQL"
helm upgrade --install esm "$ROOT/deploy/helm/esm" --kube-context "$CTX" -n "$NS" \
  --set image.repository="${IMAGE%%:*}" --set image.tag="${IMAGE##*:}" --set image.pullPolicy=Never \
  --set postgresql.bundled=false \
  --set externalDatabase.existingSecret="$INSTANCE-app-user-db-secret" \
  --set externalDatabase.sslMode=verify-full --set externalDatabase.caSecret="$INSTANCE-tls" \
  --set portal.environment=test --set portal.name=Test --set-string portal.color='#b54708' \
  --wait --timeout 8m >/dev/null
kubectl_ get pods

[[ -z "$(kubectl_ get statefulset -o name)" ]] || { echo "FAIL: the bundled PostgreSQL was installed"; exit 1; }

echo "==> Checking the portal"
kubectl_ port-forward svc/esm-api "$PORT:80" >/dev/null 2>&1 &
PF_PID=$!
disown "$PF_PID"   # stopped on purpose at the end: no "Terminated" notice
for _ in $(seq 1 30); do curl -fsS "http://127.0.0.1:$PORT/readyz" >/dev/null 2>&1 && break; sleep 1; done
echo "readyz: $(curl -fsS "http://127.0.0.1:$PORT/readyz")"
admin=$(kubectl_ get secret esm-app -o jsonpath='{.data.ESM_BOOTSTRAP_ADMIN_PASSWORD}' | base64 -d)
status=$(curl -s -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
  -d "{\"username\":\"admin\",\"password\":\"$admin\"}" "http://127.0.0.1:$PORT/api/auth/login")
[[ "$status" == "200" ]] || { echo "FAIL: admin sign-in: HTTP $status"; exit 1; }
echo "admin sign-in: OK"

echo "==> In the instance: the tables are the app user's, and its connections use TLS"
psql_() { kubectl_ exec deploy/"$INSTANCE" -- psql -U pgadmin -d esm -tAc "$1"; }
owners=$(psql_ "SELECT string_agg(DISTINCT tableowner, ',') FROM pg_tables WHERE schemaname = 'public'")
[[ "$owners" == "esm" ]] || { echo "FAIL: tables owned by '$owners'"; exit 1; }
echo "tables: $(psql_ "SELECT count(*) FROM pg_tables WHERE schemaname = 'public'"), owned by $owners"
tls=$(psql_ "SELECT bool_and(s.ssl) FROM pg_stat_ssl s JOIN pg_stat_activity a USING (pid) WHERE a.usename = 'esm'")
[[ "$tls" == "t" ]] || { echo "FAIL: a connection of the portal is not encrypted"; exit 1; }
echo "the portal's connections: encrypted"

if [[ -z "${KEEP:-}" ]]; then
  helm uninstall esm --kube-context "$CTX" -n "$NS" >/dev/null
  kubectl --context "$CTX" delete namespace "$NS" --wait=false >/dev/null
  echo "==> Removed (namespace $NS)"
fi
echo "PASS: the portal runs on your own PostgreSQL: the operator's Secret, an app user, TLS checked (verify-full)."
