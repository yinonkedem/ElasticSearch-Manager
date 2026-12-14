#!/usr/bin/env bash
# push-images.sh - load every image archive in IMAGES_DIR, retag it into ONE Harbor project, push it.
#
# Needs: HARBOR, PROJECT, IMAGES_DIR exported (see "Before you start").
# Example result:
#   docker.elastic.co/elasticsearch/elasticsearch:9.3.3 -> $HARBOR/$PROJECT/elasticsearch:9.3.3
#   docker.elastic.co/kibana/kibana:9.3.3               -> $HARBOR/$PROJECT/kibana:9.3.3
#   docker.elastic.co/eck/eck-operator:3.3.2            -> $HARBOR/$PROJECT/eck-operator:3.3.2
# Only *.tar and *.tar.gz are loaded, so the Helm chart (eck-operator-3.3.2.tgz) is left alone.
set -euo pipefail

: "${HARBOR:?export HARBOR first}"
: "${PROJECT:?export PROJECT first}"
: "${IMAGES_DIR:?export IMAGES_DIR first}"

docker login "$HARBOR"

shopt -s nullglob
files=("$IMAGES_DIR"/*.tar "$IMAGES_DIR"/*.tar.gz)
if [ ${#files[@]} -eq 0 ]; then
  echo "No .tar or .tar.gz files in $IMAGES_DIR" >&2
  exit 1
fi

pushed=()
for f in "${files[@]}"; do
  echo "== Loading $f"
  out=$(docker load -i "$f")
  echo "$out"
  imgs=$(printf '%s\n' "$out" | sed -n 's/^Loaded image: //p')
  if [ -z "$imgs" ]; then
    echo "WARNING: $f has no image name:tag inside (saved by ID). Tag and push it by hand." >&2
    continue
  fi
  for img in $imgs; do
    target="$HARBOR/$PROJECT/${img##*/}"      # keep only the last part: name:tag
    docker tag "$img" "$target"
    docker push "$target"
    pushed+=("$target")
  done
done

echo
echo "== Pushed to Harbor:"
printf '   %s\n' "${pushed[@]}"
