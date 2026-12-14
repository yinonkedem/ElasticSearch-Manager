#!/usr/bin/env bash
if grep -q $'\r' "$0" 2>/dev/null; then sed -i 's/\r$//' "$0"; exec bash "$0" "$@"; fi #  fixes Windows line endings in this file, then starts again
# setup-bundle.sh - put the uploaded upgrade folder in place on this server. Run it once on every server:
#
#   sudo bash ~/upgrade-9.3.3-to-9.5.7/setup-bundle.sh.txt     (name in the .txt bundle)
#   sudo bash ~/upgrade-9.3.3-to-9.5.7/setup-bundle.sh         (name in git)
#
# What it does:
#   1. gives the files their real names back (precheck.sh.txt -> precheck.sh ...)
#   2. removes Windows line endings, which would break bash
#   3. moves the RPMs, their .sha512 files, GPG-KEY-elasticsearch (optional) and plugin .zip files
#      into packages/ (it looks in this folder, in packages/ and in your home folder)
#   4. copies everything to /opt/elk-upgrade, owned by root, and makes the scripts runnable
#   5. tells you what is installed on this server and whether its new package is there
# Safe to run again, for example after you upload another package.
set -uo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run it with sudo:  sudo bash $0"; exit 1; }

SRC=$(cd "$(dirname "$0")" && pwd)
DEST=${UPGRADE_DEST:-/opt/elk-upgrade}
USER_HOME=$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)
ok() { printf '  [OK]   %s\n' "$*"; }
bad() { printf '  [WARN] %s\n' "$*"; }

echo "== 1. Real file names"
n=0
while IFS= read -r -d '' f; do
  mv -f "$f" "${f%.txt}" && n=$((n + 1))
done < <(find "$SRC" -type f \( -name '*.sh.txt' -o -name '*.md.txt' \) -print0)
ok "$n file(s) renamed from .txt"

echo "== 2. Line endings"
n=$(grep -rlI $'\r' "$SRC" --include='*.sh' --include='*.md' 2>/dev/null | wc -l)
if [ "$n" -gt 0 ]; then
  grep -rlI $'\r' "$SRC" --include='*.sh' --include='*.md' -Z | xargs -0 sed -i 's/\r$//'
  ok "Removed Windows line endings from $n file(s)"
else
  ok "No Windows line endings"
fi

echo "== 3. Packages"
mkdir -p "$DEST/packages/plugins"
n=0
for d in "$SRC" "$SRC/packages" "$USER_HOME"; do
  [ -d "$d" ] && [ ! "$d" -ef "$DEST/packages" ] || continue
  for f in "$d"/*.rpm "$d"/*.rpm.txt "$d"/*.rpm.sha512 "$d"/*.rpm.sha512.txt "$d"/GPG-KEY-elasticsearch "$d"/GPG-KEY-elasticsearch.txt; do
    [ -f "$f" ] || continue
    name=$(basename "$f")
    mv -f "$f" "$DEST/packages/${name%.txt}" && n=$((n + 1))   # a .txt added for the transfer comes off
  done
  for f in "$d"/plugins/*.zip "$d"/logstash-offline-plugins-*.zip; do
    [ -f "$f" ] || continue
    mv -f "$f" "$DEST/packages/plugins/" && n=$((n + 1))
  done
done
ok "$n package file(s) moved to $DEST/packages"
find "$DEST/packages" -type f -printf '         %P\n' | sort

echo "== 4. Install to $DEST"
if [ "$SRC" != "$DEST" ]; then
  # Everything except packages/ (handled above). The scripts are replaced by the uploaded ones, and so
  # is env.sh, unless the uploaded env.sh is still the unedited example: then this server's is kept.
  excl=(--exclude=./packages)
  if [ -f "$DEST/scripts/env.sh" ] && { [ ! -f "$SRC/scripts/env.sh" ] || cmp -s "$SRC/scripts/env.sh" "$SRC/scripts/env.example.sh"; }; then
    excl+=(--exclude=./scripts/env.sh)
    ok "Kept this server's env.sh (the uploaded one is missing or the unedited example)"
  fi
  (cd "$SRC" && tar "${excl[@]}" -cf - .) | tar -C "$DEST" --no-same-owner -xf - || { bad "Copy to $DEST failed"; exit 1; }
fi
chown -R root:root "$DEST"
chmod 755 "$DEST"
chmod 755 "$DEST"/scripts/*.sh "$DEST"/setup-bundle.sh 2>/dev/null
[ -f "$DEST/scripts/env.sh" ] || { cp "$DEST/scripts/env.example.sh" "$DEST/scripts/env.sh"; bad "No env.sh: copied the example. Put your values in $DEST/scripts/env.sh"; }
ok "Files are in $DEST (owner root)"

echo "== 5. This server"
# shellcheck source=scripts/lib.sh
. "$DEST/scripts/lib.sh"
load_env
products=$(installed_products)
if [ -z "$products" ]; then
  bad "Neither Elasticsearch, Kibana nor Logstash is installed here (rpm -q). Is this the right server?"
  exit 1
fi
for p in $products; do
  ok "$p $(installed_version "$p") is installed; the upgrade takes it to $TARGET_VERSION"
  f=$(pkg_file "$p")
  if [ -f "$f" ] && [ -f "$f.sha512" ]; then ok "Its package is here: $(basename "$f") + .sha512"
  else bad "Upload $(basename "$f") and its .sha512 file to your home folder, then run this again."; fi
done
if [ "${products#*elasticsearch}" != "$products" ]; then
  if me=$(es_local_host); then ok "This server is $me in ES_HOSTS"
  else bad "None of ES_HOSTS in env.sh is this server ($(local_ips | tr '\n' ' ')). Check ES_HOSTS."; fi
fi
echo
echo "Ready. Next:"
echo "  sudo -i"
echo "  cd $DEST/scripts"
echo "  ./precheck.sh"
