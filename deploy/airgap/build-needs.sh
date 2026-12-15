#!/usr/bin/env bash
# Lists everything that building the esm image downloads, for this checkout: the base images, the npm packages
# and the Python packages, with exact versions. Give the lists to whoever runs your registry and mirrors, or check
# them against what you have inside. Needs only bash, uv and node (no internet).
#   deploy/airgap/build-needs.sh            (make build-needs)   -> dist/build-needs-<version>/
# What to do with them: docs/BUILD-WITHOUT-INTERNET.md
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
VERSION=$(cat "$ROOT/VERSION")
OUT="$ROOT/dist/build-needs-$VERSION"
rm -rf "$OUT" && mkdir -p "$OUT"

# 1. Base images: the defaults of the Dockerfile's ARGs.
grep -E '^ARG (PYTHON|NODE|UV)_IMAGE=' "$ROOT/deploy/docker/Dockerfile" | cut -d= -f2 > "$OUT/base-images.txt"

# 2. npm: every package in package-lock.json. The build needs the dev tools too (TypeScript, Vite), and the
#    Linux x86-64 builds of the packages that come per platform (rolldown, lightningcss).
node -e '
  const lock = require(process.argv[1])
  const lines = Object.entries(lock.packages)
    .filter(([path]) => path)
    .map(([path, p]) => `${path.replace(/^.*node_modules\//, "")}@${p.version}`)
  console.log([...new Set(lines)].sort().join("\n"))
' "$ROOT/frontend/package-lock.json" > "$OUT/npm-packages.txt"

# 3. Python: the locked packages (without the test tools), then what building ES Manager itself needs.
(cd "$ROOT/backend" && uv export --frozen --no-dev --no-emit-project --no-hashes --no-header --no-annotate \
  --format requirements-txt) | grep -v '^\s*$' | sed 's/ *;.*//' > "$OUT/python-packages.txt"
cat > "$OUT/python-build-packages.txt" <<'EOF'
# Building ES Manager's own package (pyproject.toml: build-backend = "hatchling.build"); any recent version.
hatchling
packaging
pathspec
pluggy
trove-classifiers
EOF

cat > "$OUT/README.txt" <<EOF
What building esm:$VERSION downloads (deploy/docker/Dockerfile), and so what your network must offer:

  base-images.txt           3 images, for your registry (Harbor)
  npm-packages.txt          $(wc -l < "$OUT/npm-packages.txt" | tr -d ' ') npm packages, for an npm mirror
  python-packages.txt       $(wc -l < "$OUT/python-packages.txt" | tr -d ' ') Python packages, for a PyPI mirror (Linux x86-64, Python 3.13 files)
  python-build-packages.txt 5 more Python packages, to build ES Manager's own package
  Debian security updates   from a Debian mirror, or skip them: --build-arg APT_UPGRADE=0

How to build with them: docs/BUILD-WITHOUT-INTERNET.md
EOF
echo "Lists written to dist/build-needs-$VERSION/:"
cat "$OUT/README.txt"
