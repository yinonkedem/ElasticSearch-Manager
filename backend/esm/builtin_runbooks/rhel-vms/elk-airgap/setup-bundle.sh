#!/usr/bin/env bash
if grep -q $'\r' "$0" 2>/dev/null; then sed -i 's/\r$//' "$0"; exec bash "$0" "$@"; fi #  fixes Windows line endings in this file, then starts again
# setup-bundle.sh - put the uploaded elk-airgap folder in place on this server. Run it once on each server:
#
#   sudo bash ~/elk-airgap/setup-bundle.sh.txt        (name in the .txt bundle)
#   sudo bash ~/elk-airgap/setup-bundle.sh            (name in git)
#
# What it does:
#   1. gives the files their real names back (install-kibana.sh.txt -> install-kibana.sh ...)
#   2. removes Windows line endings, which would break bash
#   3. moves the RPMs, their .sha512 files and GPG-KEY-elasticsearch (optional) into packages/
#      (it looks in this folder, in packages/ and in your home folder)
#   4. copies everything to /opt/elk-airgap, owned by root, and makes the scripts runnable
#   5. tells you which server this is (from env.sh) and whether its package is there
# Safe to run again, for example after you upload a new version of the folder.
set -uo pipefail
[ "$(id -u)" -eq 0 ] || { echo "Run it with sudo:  sudo bash $0"; exit 1; }

SRC=$(cd "$(dirname "$0")" && pwd)
DEST=/opt/elk-airgap
USER_HOME=$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)
ok() { printf '  [OK]   %s\n' "$*"; }
bad() { printf '  [WARN] %s\n' "$*"; }

echo "== 1. Real file names"
n=0
while IFS= read -r -d '' f; do
  mv -f "$f" "${f%.txt}" && n=$((n + 1))
done < <(find "$SRC" -type f \( -name '*.sh.txt' -o -name '*.md.txt' -o -name '*.conf.txt' \) -print0)
ok "$n file(s) renamed from .txt"

echo "== 2. Line endings"
n=$(grep -rlI $'\r' "$SRC" --include='*.sh' --include='*.md' --include='*.conf' 2>/dev/null | wc -l)
if [ "$n" -gt 0 ]; then
  grep -rlI $'\r' "$SRC" --include='*.sh' --include='*.md' --include='*.conf' -Z | xargs -0 sed -i 's/\r$//'
  ok "Removed Windows line endings from $n file(s)"
else
  ok "No Windows line endings"
fi

echo "== 3. Packages"
mkdir -p "$DEST/packages"
n=0
for d in "$SRC" "$SRC/packages" "$USER_HOME"; do
  [ -d "$d" ] && [ ! "$d" -ef "$DEST/packages" ] || continue
  for f in "$d"/*.rpm "$d"/*.rpm.sha512 "$d"/*.rpm.sha512.txt "$d"/GPG-KEY-elasticsearch "$d"/GPG-KEY-elasticsearch.txt; do
    [ -f "$f" ] || continue
    name=$(basename "$f")
    mv -f "$f" "$DEST/packages/${name%.txt}" && n=$((n + 1))   # a .txt added for the transfer comes off
  done
done
ok "$n package file(s) moved to $DEST/packages"
find "$DEST/packages" -maxdepth 1 -type f -printf '         %f\n' | sort

echo "== 4. Install to $DEST"
if [ "$SRC" != "$DEST" ]; then
  # Everything except packages/ (handled above). The scripts are replaced by the uploaded ones, and so
  # is env.sh, unless the uploaded env.sh is still the unedited example: then this server's is kept.
  excl=(--exclude=./packages)
  if [ -f "$DEST/scripts/env.sh" ] && cmp -s "$SRC/scripts/env.sh" "$SRC/scripts/env.example.sh"; then
    excl+=(--exclude=./scripts/env.sh)
    ok "Kept this server's env.sh (the uploaded env.sh is the unedited example)"
  fi
  (cd "$SRC" && tar "${excl[@]}" -cf - .) | tar -C "$DEST" --no-same-owner -xf - || { bad "Copy to $DEST failed"; exit 1; }
fi
chown -R root:root "$DEST"
chmod 755 "$DEST"
chmod 755 "$DEST"/scripts/*.sh "$DEST"/setup-bundle.sh 2>/dev/null
ok "Files are in $DEST (owner root)"

echo "== 5. This server"
if [ ! -f "$DEST/scripts/env.sh" ]; then
  bad "$DEST/scripts/env.sh is missing. Create it: cp $DEST/scripts/env.example.sh $DEST/scripts/env.sh, then edit it."
  exit 1
fi
# shellcheck source=scripts/lib.sh
. "$DEST/scripts/lib.sh"
load_env
if ! detect_role; then
  bad "None of this server's IPs ($(local_ips | tr '\n' ' ')) is in env.sh. Fix the IPs in $DEST/scripts/env.sh."
  exit 1
fi
case $ROLE in
  es) what="Elasticsearch node $((NODE_INDEX + 1)) of ${#ES_IPS[@]}$([ "$NODE_INDEX" -eq 0 ] && echo ', the FIRST node')"; pkg=elasticsearch ;;
  kibana) what=Kibana; pkg=kibana ;;
  logstash) what=Logstash; pkg=logstash ;;
esac
ok "This server is $NODE_NAME ($NODE_IP): $what"
if [ -f "$(pkg_file "$pkg")" ] && [ -f "$(pkg_file "$pkg").sha512" ]; then
  ok "Its package is here: $(basename "$(pkg_file "$pkg")") + .sha512"
else
  bad "Upload $(basename "$(pkg_file "$pkg")") and its .sha512 file to your home folder, then run this again."
fi
if [ -f "$PKG_DIR/GPG-KEY-elasticsearch" ]; then
  ok "GPG-KEY-elasticsearch is here: the install also checks Elastic's signature"
else
  ok "No GPG-KEY-elasticsearch (optional): the install checks the SHA-512 checksum only"
fi
echo
echo "Ready. Next:"
echo "  sudo -i"
echo "  cd $DEST/scripts"
echo "  ./preflight.sh"
