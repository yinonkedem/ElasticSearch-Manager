#!/usr/bin/env bash
# Air-gap rehearsal: runs the bundle's linux/amd64 image on a Docker network without internet access,
# restricted like Kubernetes "restricted" pods (non-root, read-only root, no capabilities), and checks
# the portal migrates, becomes ready, serves the UI, signs in the admin - and cannot reach the internet.
# A local postgres:17 container on that network stands in for your PostgreSQL (it is not in the bundle).
#   deploy/airgap/smoke-test.sh 2.0.0      (make airgap-smoke, after make bundle)
set -euo pipefail

VERSION=${1:?usage: smoke-test.sh <version>}
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
BUNDLE="$ROOT/dist/esm-bundle-$VERSION"
NET=esm-airgap-smoke
IMAGE="esm:$VERSION"

cleanup() {
  docker rm -f esm-smoke-api esm-smoke-pg >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
}
trap cleanup EXIT
cleanup

[[ -f "$BUNDLE/images/esm-$VERSION-amd64.tar" ]] || { echo "Run 'make bundle' first"; exit 1; }
docker load -i "$BUNDLE/images/esm-$VERSION-amd64.tar" >/dev/null
docker network create --internal "$NET" >/dev/null
docker run -d --name esm-smoke-pg --network "$NET" \
  -e POSTGRES_USER=esm -e POSTGRES_PASSWORD=esm -e POSTGRES_DB=esm postgres:17 >/dev/null

RUN=(docker run --rm --platform linux/amd64 --network "$NET" --read-only --tmpfs /tmp --cap-drop ALL
     --security-opt no-new-privileges -e ESM_DATABASE_URL=postgresql+asyncpg://esm:esm@esm-smoke-pg:5432/esm)

echo "==> migrate (amd64 image, isolated network)"
"${RUN[@]}" -e ESM_BOOTSTRAP_ADMIN_USERNAME=admin -e ESM_BOOTSTRAP_ADMIN_PASSWORD=smoke-test-password \
  "$IMAGE" migrate --wait-for-db 120 | tail -1

echo "==> api (as the Production environment's portal)"
docker run -d --name esm-smoke-api --platform linux/amd64 --network "$NET" --read-only --tmpfs /tmp \
  --cap-drop ALL --security-opt no-new-privileges -e ESM_SECURE_COOKIES=false \
  -e ESM_PORTAL_ENVIRONMENT=prod -e ESM_PORTAL_NAME=Production -e ESM_PORTAL_COLOR='#b42318' \
  -e ESM_DATABASE_URL=postgresql+asyncpg://esm:esm@esm-smoke-pg:5432/esm "$IMAGE" api >/dev/null

echo "==> probing from inside the isolated network"
"${RUN[@]}" -i --entrypoint python "$IMAGE" - <<'PY'
import json, re, time, urllib.error, urllib.request

base = "http://esm-smoke-api:8080"
for _ in range(90):
    try:
        ready = json.load(urllib.request.urlopen(base + "/readyz", timeout=2))
        break
    except (urllib.error.URLError, OSError):
        time.sleep(1)
else:
    raise SystemExit("FAIL: the portal never became ready")
assert ready["status"] == "ok", ready
print("readyz:", ready)

html = urllib.request.urlopen(base + "/login", timeout=5).read().decode()
assert "<title>ES Manager</title>" in html, "UI not served"
asset = re.search(r'src="(/assets/[^"]+\.js)"', html).group(1)
assert urllib.request.urlopen(base + asset, timeout=5).status == 200
print("UI and assets: served from the image")

portal = json.load(urllib.request.urlopen(base + "/api/portal", timeout=5))
assert {k: portal[k] for k in ("name", "environment", "color")} == {"name": "Production", "environment": "prod", "color": "#b42318"}, portal
print("environment banner:", portal)

body = json.dumps({"username": "admin", "password": "smoke-test-password"}).encode()
request = urllib.request.Request(base + "/api/auth/login", data=body, headers={"Content-Type": "application/json"})
assert urllib.request.urlopen(request, timeout=5).status == 200
print("admin sign-in: OK")

try:
    urllib.request.urlopen("https://pypi.org", timeout=5)
    raise SystemExit("FAIL: this network can reach the internet; the test proves nothing")
except (urllib.error.URLError, OSError):
    print("internet: unreachable, as in the air-gap")
PY
echo "PASS: the bundle's amd64 image runs with no internet access."
