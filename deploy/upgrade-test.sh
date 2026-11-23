#!/usr/bin/env bash
# Upgrade and restore drill in the local kind cluster, under Pod Security "restricted" (as on Tanzu):
#   1. installs the previous release (built from its git commit) and adds data through the API
#   2. upgrades to this checkout with Helm: the migrations run, the data is kept, the new pages answer
#   3. backs up, copies the backup off the cluster, loses data, and restores it the way INSTALL.md says
#   deploy/upgrade-test.sh [previous-commit]     default: a36a385 (v1.7.1)      (make upgrade-test)
#   KEEP=1 deploy/upgrade-test.sh                leave the release running afterwards
# Uses the kind context explicitly: the current kubectl context is never changed.
set -euo pipefail

OLD_REF=${1:-a36a385}
CLUSTER=esm-test
NS=esm-upgrade
CTX="kind-$CLUSTER"
PORT=18082
ROOT=$(cd "$(dirname "$0")/.." && pwd)
WORK=$(mktemp -d)
OLD_DIR="$WORK/previous"
JAR="$WORK/cookies"

kubectl_() { kubectl --context "$CTX" -n "$NS" "$@"; }
cleanup() {
  [[ -n "${PF_PID:-}" ]] && kill "$PF_PID" 2>/dev/null || true
  git -C "$ROOT" worktree remove --force "$OLD_DIR" 2>/dev/null || true
  rm -rf "$WORK"
}
trap cleanup EXIT

forward() {
  [[ -n "${PF_PID:-}" ]] && kill "$PF_PID" 2>/dev/null || true
  kubectl_ port-forward svc/esm-api "$PORT:80" >/dev/null 2>&1 &
  PF_PID=$!
  disown "$PF_PID"   # stopped on purpose later: no "Terminated" notice
  for _ in $(seq 1 60); do curl -fsS "http://127.0.0.1:$PORT/readyz" >/dev/null 2>&1 && return; sleep 1; done
  echo "the portal did not become ready"; exit 1
}

sign_in() {
  local password
  password=$(kubectl_ get secret esm-app -o jsonpath='{.data.ESM_BOOTSTRAP_ADMIN_PASSWORD}' | base64 -d)
  CSRF=$(curl -fsS -c "$JAR" -H 'Content-Type: application/json' \
    -d "{\"username\":\"admin\",\"password\":\"$password\"}" "http://127.0.0.1:$PORT/api/auth/login" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["csrf_token"])')
}

api() {  # api METHOD PATH [JSON] -> body
  local method=$1 path=$2 body=${3:-}
  curl -fsS -b "$JAR" -X "$method" -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' \
    ${body:+-d "$body"} "http://127.0.0.1:$PORT$path"
}

has() {  # has JSON-ARRAY-PATH FIELD VALUE
  api GET "$1" | python3 -c "import json,sys; sys.exit(0 if any(x.get('$2') == '$3' for x in json.load(sys.stdin)) else 1)"
}

echo "==> Building the previous release ($OLD_REF) and this checkout for this machine"
git -C "$ROOT" worktree add --detach "$OLD_DIR" "$OLD_REF" >/dev/null
docker build -q -f "$OLD_DIR/deploy/docker/Dockerfile" -t esm:previous-local "$OLD_DIR" >/dev/null
docker build -q -f "$ROOT/deploy/docker/Dockerfile" -t esm:current-local "$ROOT" >/dev/null
kind load docker-image esm:previous-local esm:current-local postgres:17 --name "$CLUSTER" >/dev/null

kubectl --context "$CTX" create namespace "$NS" --dry-run=client -o yaml | kubectl --context "$CTX" apply -f - >/dev/null
kubectl --context "$CTX" label namespace "$NS" --overwrite pod-security.kubernetes.io/enforce=restricted \
  pod-security.kubernetes.io/enforce-version=latest >/dev/null
COMMON=(--kube-context "$CTX" -n "$NS" --set image.repository=esm --set image.pullPolicy=Never
  --set postgresql.image.pullPolicy=Never --set postgresql.size=2Gi --set postgresql.backup.size=2Gi
  --set portal.environment=test --set portal.name=Test --set-string portal.color='#b54708' --wait --timeout 8m)

echo "==> [1/3] Installing $(cat "$OLD_DIR/VERSION") and adding data"
helm install esm "$OLD_DIR/deploy/helm/esm" "${COMMON[@]}" --set image.tag=previous-local >/dev/null
forward
sign_in
api POST /api/admin/environments '{"slug":"drill","name":"Upgrade drill"}' >/dev/null
api POST /api/admin/users '{"username":"drill-viewer","password":"drill-viewer-pass-1","roles":["viewer"]}' >/dev/null
has /api/environments slug drill && echo "    environment 'drill' and user 'drill-viewer' created"
# A project and a request made before 1.4 (migration 0013 gives requests a kind and projects a retired state).
project_id=$(api POST /api/projects '{"slug":"drill","name":"Drill project"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
request_id=$(api POST /api/requests '{"title":"Drill request","form":{"project":{"slug":"drill-new","name":"Drill new"}}}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
echo "    project 'drill' and a draft request created"
# A guide written before 1.6 (the visual editor reads and writes the same Markdown).
api POST /api/guides '{"title":"Drill guide","audience":"team","body":"## Steps\n\n1. One\n2. Two"}' >/dev/null

echo "==> [2/3] Upgrading to $(cat "$ROOT/VERSION") with helm upgrade"
helm upgrade esm "$ROOT/deploy/helm/esm" "${COMMON[@]}" --set image.tag=current-local >/dev/null
forward
sign_in
has /api/environments slug drill || { echo "FAIL: the environment was lost in the upgrade"; exit 1; }
has /api/admin/users username drill-viewer || { echo "FAIL: the user was lost in the upgrade"; exit 1; }
for page in /api/advisor/summary /api/audit/status /api/reports/requests /api/requests; do
  api GET "$page" >/dev/null || { echo "FAIL: $page"; exit 1; }
done
# 1.1: each person's language and theme are kept (migration 0011), and the server answers in Hebrew.
api PUT /api/auth/me/preferences '{"language":"he","theme":"dark"}' \
  | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["language"] == "he" else 1)' \
  || { echo "FAIL: preferences are not kept"; exit 1; }
curl -fsS -b "$JAR" -H 'Accept-Language: he' "http://127.0.0.1:$PORT/api/advisor/rules" | grep -q 'יותר מדי shards' \
  || { echo "FAIL: the server does not answer in Hebrew"; exit 1; }
# 1.2: guides with their pictures (migration 0012), and the built-in automations.
png=$(python3 -c 'import base64; print(base64.b64encode(b"\x89PNG\r\n\x1a\n" + bytes(32)).decode())')
picture=$(api POST /api/guides/new/images "{\"filename\":\"drill.png\",\"data\":\"$png\"}" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["url"])')
api POST /api/guides "{\"title\":\"Drill runbook\",\"audience\":\"team\",\"body\":\"Steps ![shot]($picture)\"}" >/dev/null
has /api/guides slug drill-runbook || { echo "FAIL: a guide cannot be saved"; exit 1; }
has /api/automations slug ad-group-like-role || { echo "FAIL: the automations do not answer"; exit 1; }
# 1.4: an earlier request is a new one; an earlier project takes a change request and has a report; a Word
# document becomes a guide that keeps the document (migration 0013).
api GET "/api/requests/$request_id" | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["kind"] == "new" else 1)' \
  || { echo "FAIL: a request made before the upgrade has no kind"; exit 1; }
api POST "/api/projects/$project_id/requests" '{"kind":"change"}' \
  | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["kind"] == "change" else 1)' \
  || { echo "FAIL: a project made before the upgrade cannot take a change request"; exit 1; }
api GET "/api/projects/$project_id/report" >/dev/null || { echo "FAIL: the project report"; exit 1; }
docx=$(base64 < "$ROOT/frontend/e2e/fixtures/logstash-guide.docx" | tr -d '\n')
api POST /api/guides/import "{\"files\":[{\"name\":\"drill-word.docx\",\"data\":\"$docx\"}]}" >/dev/null
word_file=$(api GET /api/guides/drill-word | python3 -c 'import json,sys; print(json.load(sys.stdin)["files"][0]["id"])') \
  || { echo "FAIL: a Word document does not become a guide with its document"; exit 1; }
# 1.5: a project rule may be a whole system (migration 0014), and the cluster report's naming rule answers.
api POST "/api/projects/$project_id/rules" '{"kind":"system","pattern":"drill","priority":100}' \
  | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["kind"] == "system" else 1)' \
  || { echo "FAIL: a system rule cannot be saved"; exit 1; }
api GET /api/report-naming | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["separators"] == "-_" else 1)' \
  || { echo "FAIL: the report's naming rule does not answer"; exit 1; }
# 1.6: a guide written before the upgrade keeps its text exactly.
api GET /api/guides/drill-guide | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin)["body"] == "## Steps\n\n1. One\n2. Two" else 1)' \
  || { echo "FAIL: a guide written before the upgrade changed"; exit 1; }
# 1.7: the portals of the other environments are listed, and come back as written.
api PUT /api/system/portal-links '{"links":[{"name":"Production","url":"https://esm.prod.example.local/","color":"#B42318"}]}' >/dev/null
api GET /api/system/portal-links | python3 -c 'import json,sys; sys.exit(0 if json.load(sys.stdin) == [{"name": "Production", "url": "https://esm.prod.example.local", "color": "#b42318"}] else 1)' \
  || { echo "FAIL: the links to the other portals are not kept"; exit 1; }
echo "    data kept; the new pages answer, also in Hebrew; readyz: $(curl -fsS "http://127.0.0.1:$PORT/readyz")"

echo "==> [3/3] Restore drill: back up, copy the backup off the cluster, lose data, restore"
kubectl_ exec esm-postgresql-0 -c backup -- sh /scripts/backup.sh now
dump=$(kubectl_ exec esm-postgresql-0 -c backup -- sh -c 'ls -t /backups/esm-*.dump | head -1')
kubectl_ cp -c backup "esm-postgresql-0:$dump" "$WORK/offsite.dump" >/dev/null
echo "    copied off the cluster: $(du -h "$WORK/offsite.dump" | cut -f1)"
kubectl_ exec esm-postgresql-0 -c backup -- sh -c 'rm -f /backups/esm-*.dump'   # the volume is lost too
api DELETE /api/admin/environments/"$(api GET /api/environments | python3 -c \
  'import json,sys; print(next(e["id"] for e in json.load(sys.stdin) if e["slug"] == "drill"))')" >/dev/null
has /api/environments slug drill && { echo "FAIL: the environment was not deleted"; exit 1; }
api DELETE /api/guides/drill-runbook >/dev/null
echo "    environment 'drill' and the runbook deleted (the data loss)"
kubectl_ cp -c backup "$WORK/offsite.dump" esm-postgresql-0:/backups/esm-restore.dump >/dev/null
kubectl_ scale deploy/esm-api deploy/esm-worker --replicas=0 >/dev/null
kubectl_ wait --for=delete pod -l 'app.kubernetes.io/component in (api,worker)' --timeout 120s >/dev/null
kubectl_ exec esm-postgresql-0 -c backup -- \
  sh -c 'pg_restore --clean --if-exists -d "$PGDATABASE" /backups/esm-restore.dump'
kubectl_ scale deploy/esm-api --replicas=2 >/dev/null
kubectl_ scale deploy/esm-worker --replicas=1 >/dev/null
kubectl_ rollout status deploy/esm-api --timeout 180s >/dev/null
forward
sign_in
has /api/environments slug drill || { echo "FAIL: the restore did not bring the environment back"; exit 1; }
has /api/guides slug drill-runbook || { echo "FAIL: the restore did not bring the runbook back"; exit 1; }
curl -fsS -b "$JAR" -o /dev/null "http://127.0.0.1:$PORT$picture" || { echo "FAIL: the runbook's picture is gone"; exit 1; }
curl -fsS -b "$JAR" -o /dev/null "http://127.0.0.1:$PORT/api/guides/drill-word/files/$word_file" \
  || { echo "FAIL: the Word document of a guide is gone"; exit 1; }
echo "    restored from the off-cluster copy: environment 'drill', the runbook with its picture and the Word guide's document are back"

if [[ -z "${KEEP:-}" ]]; then
  helm uninstall esm --kube-context "$CTX" -n "$NS" >/dev/null
  kubectl --context "$CTX" delete namespace "$NS" --wait=false >/dev/null   # test data only
fi
echo "PASS: $(cat "$OLD_DIR/VERSION") -> $(cat "$ROOT/VERSION") upgrades with its data, and a backup copied off the cluster restores."
