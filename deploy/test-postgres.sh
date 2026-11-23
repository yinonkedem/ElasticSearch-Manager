#!/usr/bin/env bash
# For the kind tests only (k8s-test.sh, upgrade-test.sh): a stand-in for your PostgreSQL, made the way a Tanzu
# Postgres instance hands one over. It is never part of a bundle.
#   - the app user Secret <instance>-app-user-db-secret (host, port, database, username, password)
#   - an app user that may create tables but does not own the database (pgadmin owns it)
#   - TLS only, with the instance's CA and certificate in <instance>-tls (ca.crt, tls.crt, tls.key)
#   deploy/test-postgres.sh <kube-context> <namespace>       the instance is esm-postgres; postgres:17 must be loaded
set -euo pipefail

CTX=${1:?usage: test-postgres.sh <kube-context> <namespace>}
NS=${2:?usage: test-postgres.sh <kube-context> <namespace>}
PG_IMAGE=postgres:17
INSTANCE=esm-postgres
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

kubectl_() { kubectl --context "$CTX" -n "$NS" "$@"; }

echo "==> A stand-in for your PostgreSQL ($INSTANCE, PostgreSQL 17), handed over the Tanzu Postgres way"
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=esm-test-postgres-ca" \
  -keyout "$WORK/ca.key" -out "$WORK/ca.crt" 2>/dev/null
openssl req -newkey rsa:2048 -nodes -subj "/CN=$INSTANCE" -keyout "$WORK/tls.key" -out "$WORK/tls.csr" 2>/dev/null
printf 'subjectAltName=DNS:%s,DNS:%s.%s.svc,DNS:%s.%s.svc.cluster.local\n' "$INSTANCE" "$INSTANCE" "$NS" "$INSTANCE" "$NS" \
  > "$WORK/san.ext"
openssl x509 -req -in "$WORK/tls.csr" -CA "$WORK/ca.crt" -CAkey "$WORK/ca.key" -CAcreateserial -days 2 \
  -extfile "$WORK/san.ext" -out "$WORK/tls.crt" 2>/dev/null
kubectl_ create secret generic "$INSTANCE-tls" --from-file="$WORK/ca.crt" --from-file="$WORK/tls.crt" \
  --from-file="$WORK/tls.key" --dry-run=client -o yaml | kubectl_ apply -f - >/dev/null

password="$(openssl rand -base64 18)/&@:%"   # characters an address must escape
kubectl_ create secret generic "$INSTANCE-app-user-db-secret" --from-literal=host="$INSTANCE" \
  --from-literal=port=5432 --from-literal=database=esm --from-literal=username=esm \
  --from-literal=password="$password" --dry-run=client -o yaml | kubectl_ apply -f - >/dev/null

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
echo "    ready: Secrets $INSTANCE-app-user-db-secret and $INSTANCE-tls, service $INSTANCE"
