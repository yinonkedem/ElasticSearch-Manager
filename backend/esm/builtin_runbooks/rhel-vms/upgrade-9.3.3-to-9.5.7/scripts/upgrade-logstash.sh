#!/usr/bin/env bash
# upgrade-logstash.sh - upgrade Logstash on this server to TARGET_VERSION. Run as root, after
# Elasticsearch (and normally Kibana). With several Logstash servers: one at a time, so the others keep
# taking events.
#
# Usage: ./upgrade-logstash.sh [--dry-run] [--yes]
#
# Checks: every Elasticsearch node runs TARGET_VERSION, the package, what 9.4 and 9.5 changed for your
# pipelines (kafka partitioner, the pipe plugin, Java 21), plugins that the new package does not ship.
# Then: stop (Beats senders wait and retry; a persistent queue keeps its events on disk), rpm -U
# (logstash.yml, pipelines and keystore are kept), offline plugin pack if you need one, a config test,
# start, and it waits until every pipeline runs.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
need_root
load_env
DRY=no
for arg in "$@"; do
  case $arg in
    --dry-run) DRY=yes ;;
    --yes) ASSUME_YES=yes ;;
    -h | --help) sed -n '2,13p' "$0"; exit 0 ;;
    *) die "Unknown argument '$arg'. Use: ./upgrade-logstash.sh [--dry-run] [--yes]" ;;
  esac
done

WANT=$TARGET_VERSION
HAVE=$(installed_version logstash)
[ -n "$HAVE" ] || die "Logstash is not installed on this server."
LS_HOME=/usr/share/logstash
LYML=/etc/logstash/logstash.yml
SYSCONFIG=/etc/sysconfig/logstash
api_host=$(yml_value "$LYML" api.http.host)
case $api_host in '' | 0.0.0.0 | localhost) api_host=127.0.0.1 ;; esac
api_port=$(yml_value "$LYML" api.http.port)
api_port=${api_port%%-*}
LS_API="http://$(url_host "$api_host"):${api_port:-9600}"

# The pipeline files: from pipelines.yml, else conf.d
pipeline_files() {
  local p
  p=$(grep -E '^[[:space:]-]*path\.config[[:space:]]*:' /etc/logstash/pipelines.yml 2>/dev/null | sed -E "s/^[^:]+:[[:space:]]*//; s/^[\"']//; s/[\"'][[:space:]]*$//")
  [ -n "$p" ] || p='/etc/logstash/conf.d/*.conf'
  echo "$p"
}
pipeline_ids() { grep -E '^[[:space:]]*-[[:space:]]*pipeline\.id[[:space:]]*:' /etc/logstash/pipelines.yml 2>/dev/null | sed -E "s/^[^:]+:[[:space:]]*//; s/[\"']//g; s/[[:space:]]+#.*$//"; }

ls_running() {
  local out ids id
  out=$(curl -s --max-time 5 "$LS_API/_node/pipelines" 2>/dev/null) || return 1
  [ "$(json_get version <<<"$out")" = "$WANT" ] || return 1
  ids=$(pipeline_ids)
  [ -n "$ids" ] || ids=main
  for id in $ids; do py 'sys.exit(0 if a[0] in (d or {}).get("pipelines", {}) else 1)' "$id" <<<"$out" || return 1; done
}

step "Logstash on $(hostname): $HAVE -> $WANT"
if [ "$HAVE" != "$WANT" ]; then
  ver_ge "$WANT" "$HAVE" || die "$WANT is older than $HAVE: Elastic does not support downgrades."
  verify_package logstash
  stop_if_failed
fi
need_password

step "Before"
es_plan || die "Cannot read the Elasticsearch nodes (HTTP $ES_CODE): $ES_BODY"
left=$(awk -F'\t' '$9 == "todo" {printf "%s ", $3}' <<<"$PLAN")
if [ -z "$left" ]; then pass "Every Elasticsearch node runs $WANT"
else fail "Logstash goes after Elasticsearch. Still on the old version: $left"; fi
files=$(pipeline_files)
# shellcheck disable=SC2086   # the globs in path.config are meant to expand
for f in $files; do
  [ -f "$f" ] || continue
  grep -qE 'partitioner[[:space:]]*=>[[:space:]]*"?(default|uniform_sticky)' "$f" &&
    fail "$f: kafka partitioner default/uniform_sticky no longer exists in 9.5: remove that line"
  grep -qE '^[^#]*\bpipe[[:space:]]*\{' "$f" && ! compgen -G "$PLUGIN_DIR/logstash-offline-plugins-*.zip" >/dev/null &&
    fail "$f uses the pipe plugin, which 9.5 does not ship: put an offline pack with it in $PLUGIN_DIR"
done
if grep -hqE '^[[:space:]]*(export[[:space:]]+)?(LS_JAVA_HOME|JAVA_HOME)=.+' "$SYSCONFIG" /etc/default/logstash /etc/logstash/startup.options 2>/dev/null; then
  warn "Logstash is set to use its own Java: 9.4 and later need Java 21 or later (the bundled JDK is safest)"
fi
pack=$(compgen -G "$PLUGIN_DIR/logstash-offline-plugins-*.zip" | head -n1)
[ -n "$pack" ] && info "Offline plugin pack to install after the upgrade: $(basename "$pack")"
if [ "$(yml_value "$LYML" queue.type)" = persisted ]; then info "Persistent queue: its events stay on disk while Logstash is stopped"; fi

if [ "$HAVE" = "$WANT" ]; then
  info "The package is already $WANT. Making sure Logstash runs."
  [ "$DRY" = yes ] && { summary; exit $?; }
  systemctl is-active -q logstash || systemctl start logstash
  wait_for 300 "every pipeline to run on $WANT" ls_running || die "The pipelines did not start: tail -n 50 /var/log/logstash/logstash-plain.log"
  pass "Logstash $WANT: every pipeline runs"
  summary
  exit $?
fi
if [ "$DRY" = yes ]; then echo; info "Dry run: nothing changed."; summary; exit $?; fi
stop_if_failed
echo
confirm "Upgrade Logstash on $(hostname) to $WANT now? It stops for a few minutes; Beats senders wait and retry." || { echo "Nothing changed."; exit 1; }

step "Upgrade"
echo "  Stopping Logstash (it finishes the events in flight first; this can take a minute) ..."
systemctl stop logstash || die "Could not stop Logstash"
pass "Logstash stopped"
rpm_upgrade logstash
if [ -n "$pack" ]; then
  if "$LS_HOME/bin/logstash-plugin" install "file://$pack" >>"$LOG_DIR/plugins.log" 2>&1; then pass "Offline plugin pack installed: $(basename "$pack")"
  else die "The offline plugin pack did not install (see $LOG_DIR/plugins.log). Logstash is stopped: fix it, then run this again."; fi
fi

step "Configuration test (as user logstash, about a minute per pipeline)"
mkdir -p "$LOG_DIR"
while IFS= read -r cfg; do
  [ -n "$cfg" ] || continue
  tmpdata=$(mktemp -d /var/lib/logstash/configtest.XXXXXX)
  chown logstash:logstash "$tmpdata"
  testlog=$LOG_DIR/logstash-configtest-$(date +%Y%m%d-%H%M%S).log
  # The keystore password (if any) comes from /etc/sysconfig/logstash, as when systemd starts Logstash
  (
    set -a
    # shellcheck disable=SC1090
    [ -r "$SYSCONFIG" ] && . "$SYSCONFIG"
    set +a
    runuser -u logstash -- "$LS_HOME/bin/logstash" --path.settings /etc/logstash --path.data "$tmpdata" \
      --path.config "$cfg" --config.test_and_exit
  ) >"$testlog" 2>&1
  rc=$?
  rm -rf "$tmpdata"
  if [ $rc -eq 0 ] && grep -q 'Configuration OK' "$testlog"; then
    pass "Configuration OK: $cfg"
  else
    grep -iE 'error|exception|cannot' "$testlog" | tail -n 15 | cut -c1-300
    die "The configuration test of $cfg failed (full output: $testlog). Logstash is stopped: fix the pipeline, then run this again."
  fi
done <<<"$files"

systemctl start logstash || die "Logstash did not start: journalctl -u logstash -n 50"
pass "Logstash started"
wait_for 300 "every pipeline to run on $WANT" ls_running ||
  die "The pipelines did not start: tail -n 50 /var/log/logstash/logstash-plain.log"
pass "Logstash $WANT: every pipeline runs ($(pipeline_ids | tr '\n' ' ' | sed 's/ $//'))"
summary
