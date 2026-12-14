#!/usr/bin/env bash
# upgrade-kibana.sh - upgrade Kibana on this server to TARGET_VERSION. Run as root, after the last
# Elasticsearch node. Kibana has NO rolling upgrade: every Kibana server is stopped before the first one
# starts with the new version (old and new Kibana together can lose saved objects).
#
# Usage: ./upgrade-kibana.sh [stop|--dry-run] [--yes] [--others-checked]
#   ./upgrade-kibana.sh stop        1. on EVERY Kibana server (MultiExec): stop Kibana
#   ./upgrade-kibana.sh             2. on one Kibana server; when it says "available", on the others
#   ./upgrade-kibana.sh --dry-run   only the checks
#   --others-checked                you checked yourself that no other Kibana runs the old version
#
# Checks: every Elasticsearch node runs TARGET_VERSION, no other Kibana answers with the old version,
# the package, plugins, a recent snapshot with Kibana's feature state. Then: stop, rpm -U (kibana.yml is
# kept), plugins, 9.5's browser-language setting (KIBANA_KEEP_ENGLISH), start, and it waits until Kibana is
# "available" with the new version. The first start migrates the saved objects: a few minutes.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
need_root
load_env
MODE=upgrade
OTHERS_CHECKED=no
for arg in "$@"; do
  case $arg in
    stop) MODE=stop ;;
    --dry-run) MODE=dry ;;
    --yes) ASSUME_YES=yes ;;
    --others-checked) OTHERS_CHECKED=yes ;;
    -h | --help) sed -n '2,17p' "$0"; exit 0 ;;
    *) die "Unknown argument '$arg'. Use: ./upgrade-kibana.sh [stop|--dry-run] [--yes]" ;;
  esac
done

WANT=$TARGET_VERSION
HAVE=$(installed_version kibana)
[ -n "$HAVE" ] || die "Kibana is not installed on this server."
KYML=/etc/kibana/kibana.yml
KP=/usr/share/kibana/bin/kibana-plugin

if [ "$MODE" = stop ]; then
  step "Stop Kibana on $(hostname)"
  if [ "$HAVE" = "$WANT" ]; then info "Kibana here is already $WANT: it may keep running"; exit 0; fi
  systemctl stop kibana || die "Could not stop Kibana"
  pass "Kibana $HAVE stopped. When every Kibana server is stopped: ./upgrade-kibana.sh on one of them"
  exit 0
fi

# Where this Kibana answers, from kibana.yml
k_host=$(yml_value "$KYML" server.host)
case $k_host in '' | localhost | 0.0.0.0 | '::' | '"::"') k_host=127.0.0.1 ;; esac
k_port=$(yml_value "$KYML" server.port)
k_scheme=http
K_TLS=()
if [ "$(yml_value "$KYML" server.ssl.enabled)" = true ]; then k_scheme=https K_TLS=(-k); fi   # local check of this server only
K_URL="$k_scheme://$(url_host "$k_host"):${k_port:-5601}"
K_BASE=$(yml_value "$KYML" server.basePath)

# K_LEVEL and K_VER of this Kibana (available, degraded, unavailable ...)
kibana_status() {
  local out p
  for p in "$K_BASE" ''; do
    out=$(curl -s --max-time 10 "${K_TLS[@]}" -K <(_curl_auth) "$K_URL$p/api/status" 2>/dev/null)
    K_LEVEL=$(json_get status.overall.level <<<"$out")
    K_VER=$(json_get version.number <<<"$out")
    [ -n "$K_VER" ] && return 0
  done
  return 1
}
kibana_ready() { kibana_status && [ "$K_LEVEL" = available ] && [ "$K_VER" = "$WANT" ]; }

# The version another Kibana shows on its login page (no password sent)
remote_kibana_version() {
  local h=$1 s page
  for s in http https; do
    page=$(curl -s -k --max-time 10 "$s://$(url_host "$h"):$KIBANA_PORT${K_BASE}/login" 2>/dev/null) || continue
    grep -oE 'version(&quot;|")[[:space:]]*:[[:space:]]*(&quot;|")[0-9]+\.[0-9]+\.[0-9]+' <<<"$page" |
      grep -oE '[0-9]+\.[0-9]+\.[0-9]+$' | head -n1
    return 0
  done
}

wait_available() {
  WAIT_STEP=10 wait_for 900 "Kibana $WANT to be available (saved object migrations run at the first start)" kibana_ready ||
    die "Kibana is not available after 15 minutes ($K_LEVEL ${K_VER:-no answer}). Look at: journalctl -u kibana -n 50
  and /var/log/kibana/kibana.log. Then run ./upgrade-kibana.sh again."
  pass "Kibana $WANT is available at $K_URL"
}

step "Kibana on $(hostname): $HAVE -> $WANT"
if [ "$HAVE" != "$WANT" ]; then
  ver_ge "$WANT" "$HAVE" || die "$WANT is older than $HAVE: Elastic does not support downgrades."
  verify_package kibana
  stop_if_failed
fi
need_password

step "Before"
es_plan || die "Cannot read the Elasticsearch nodes (HTTP $ES_CODE): $ES_BODY"
left=$(awk -F'\t' '$9 == "todo" {printf "%s ", $3}' <<<"$PLAN")
if [ -z "$left" ]; then pass "Every Elasticsearch node runs $WANT"
else fail "Upgrade every Elasticsearch node first. Still on the old version: $left"; fi
es_req GET /_cluster/health
st=$(json_get status <<<"$ES_BODY")
[ "$st" = red ] && fail "The cluster is red" || pass "Cluster is $st"

for h in "${KIBANA_HOSTS[@]}"; do
  is_local_host "$h" && continue
  if [ "$OTHERS_CHECKED" = yes ]; then info "$h: not checked (--others-checked)"; continue; fi
  if ! tcp_open "$h" "$KIBANA_PORT"; then pass "Kibana on $h does not answer (stopped)"; continue; fi
  v=$(remote_kibana_version "$h")
  if [ "$v" = "$WANT" ]; then pass "Kibana on $h already runs $WANT"
  elif [ -n "$v" ]; then fail "Kibana on $h still runs $v: run ./upgrade-kibana.sh stop there first"
  else fail "Something answers on $h:$KIBANA_PORT and its version is unknown. Stop Kibana there (./upgrade-kibana.sh stop); if it already runs $WANT, run this with --others-checked"; fi
done

installed_plugins=$(find /usr/share/kibana/plugins -mindepth 1 -maxdepth 1 -type d -printf '%f ' 2>/dev/null)
zips=$(find "$PLUGIN_DIR/kibana" -maxdepth 1 -name "*$WANT*.zip" 2>/dev/null)
if [ -z "$installed_plugins" ]; then pass "No Kibana plugins"
elif [ -n "$zips" ]; then pass "Plugins ${installed_plugins% }: $(wc -l <<<"$zips") $WANT .zip file(s) in $PLUGIN_DIR/kibana"
else fail "Plugins ${installed_plugins% } need their $WANT build as .zip files in $PLUGIN_DIR/kibana"; fi

if [ -n "$SNAPSHOT_REPO" ] && es_req GET "/_snapshot/$SNAPSHOT_REPO/_all?sort=start_time&order=desc&size=5" &&
  py 'import time; s=[x for x in d.get("snapshots",[]) if x.get("state")=="SUCCESS" and any(f.get("feature_name")=="kibana" for f in x.get("feature_states",[]))]; sys.exit(0 if s and time.time()*1000-s[0]["start_time_in_millis"] < 86400000 else 1)' <<<"$ES_BODY"; then
  pass "A snapshot from the last 24 hours holds Kibana's saved objects (your way back)"
else
  warn "No snapshot from the last 24 hours with Kibana's feature state: the way back after a failed migration (./snapshot.sh)"
fi

if [ "$HAVE" = "$WANT" ]; then
  info "The package is already $WANT. Making sure Kibana runs."
  [ "$MODE" = dry ] && { summary; exit $?; }
  systemctl is-active -q kibana || systemctl start kibana
  wait_available
  summary
  exit $?
fi
if [ "$MODE" = dry ]; then echo; info "Dry run: nothing changed."; summary; exit $?; fi
stop_if_failed
echo
confirm "Upgrade Kibana on $(hostname) to $WANT now?" || { echo "Nothing changed."; exit 1; }

step "Upgrade"
systemctl stop kibana || die "Could not stop Kibana"
pass "Kibana stopped"
rpm_upgrade kibana
if [ -n "$installed_plugins" ]; then
  for p in $installed_plugins; do "$KP" remove "$p" >>"$LOG_DIR/plugins.log" 2>&1; done
  while IFS= read -r z; do
    if "$KP" install "file://$z" >>"$LOG_DIR/plugins.log" 2>&1; then pass "Plugin $(basename "$z") installed"
    else die "Plugin $(basename "$z") did not install (see $LOG_DIR/plugins.log). Kibana is stopped: fix it, then run this again."; fi
  done <<<"$zips"
fi

if [ "$KIBANA_KEEP_ENGLISH" = yes ]; then
  set_key() {  # add KEY: VALUE to kibana.yml if the key is not set yet
    if grep -qE "^[[:space:]]*${1//./\\.}[[:space:]]*:" "$KYML"; then info "$1 is already set in kibana.yml: kept"
    else backup_once "$KYML"; printf '%s: %s\n' "$1" "$2" >>"$KYML"; pass "kibana.yml: $1: $2"; fi
  }
  if ver_ge "$WANT" 9.5.6; then
    set_key i18n.detectBrowserLocale false
    set_key i18n.allowLocaleCookie false
  elif ver_ge "$WANT" 9.5.0; then
    set_key i18n.locales '["en"]'
  fi
fi

systemctl start kibana || die "Kibana did not start: journalctl -u kibana -n 50"
pass "Kibana started"
wait_available
others=''
for h in "${KIBANA_HOSTS[@]}"; do
  is_local_host "$h" && continue
  [ "$(remote_kibana_version "$h")" = "$WANT" ] || others+="$h "
done
if [ -n "$others" ]; then info "Now the other Kibana server(s), ${others% }: ./upgrade-kibana.sh on each (they may go together)"
else info "Next: Logstash, ./upgrade-logstash.sh on each Logstash server"; fi
summary
