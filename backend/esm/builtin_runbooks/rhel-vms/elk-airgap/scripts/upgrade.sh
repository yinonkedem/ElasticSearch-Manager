#!/usr/bin/env bash
# upgrade.sh - upgrade this VM to the version in env.sh. Run as root, one VM at a time, in this order:
#   1. the Elasticsearch nodes, the elected master LAST (the script tells you which one that is)
#   2. Kibana
#   3. Logstash
#
#   ./upgrade.sh             upgrade this VM (if it stopped half-way, running it again finishes the job)
#   ./upgrade.sh --dry-run   only the checks, change nothing
#
# Before: put the new RPMs (+ .sha512) in packages/, change ELASTIC_VERSION in env.sh on every VM,
# take a snapshot, and read the release notes (runbook: "Upgrade to a new version later").
# Elasticsearch follows Elastic's rolling upgrade: replica allocation paused, flush, stop, rpm -U,
# start, wait for the node, allocation back on, wait for the shards. RPM keeps your config files.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
need_root
load_env
require_role
DRY=no
[ "${1:-}" = --dry-run ] && DRY=yes

case $ROLE in es) PKG=elasticsearch ;; *) PKG=$ROLE ;; esac
WANT=$(pkg_version "$PKG")
HAVE=$(installed_version "$PKG")

step "Upgrade $PKG on $NODE_NAME: ${HAVE:-not installed} -> $WANT"
[ -n "$HAVE" ] || die "$PKG is not installed here. Use the install script."
if [ "$HAVE" != "$WANT" ]; then
  ver_ge "$WANT" "$HAVE" || die "$WANT is older than $HAVE: Elastic does not support downgrades."
  if [ "${HAVE%%.*}" != "${WANT%%.*}" ]; then
    warn "MAJOR upgrade (${HAVE%%.*} -> ${WANT%%.*}): run the Upgrade Assistant in Kibana first and read the breaking changes."
    confirm "  Continue anyway?" || exit 1
  fi
  verify_package "$PKG"
  stop_if_failed
fi

# stop, rpm -U, then list config files that RPM did not overwrite
upgrade_rpm() {
  local unit=$1 new
  systemctl stop "$unit" || die "Could not stop $unit"
  pass "$unit stopped"
  rpm -U "$(pkg_file "$PKG")" || die "rpm -U failed. $unit is stopped: fix the problem, then run this script again."
  pass "Package upgraded to $(installed_version "$PKG")"
  systemctl daemon-reload
  new=$(find "/etc/$PKG" /etc/sysconfig -maxdepth 2 \( -name '*.rpmnew' -o -name '*.rpmsave' \) -newer "$(pkg_file "$PKG")" 2>/dev/null)
  if [ -n "$new" ]; then
    warn "RPM kept your config and wrote the new defaults beside it. Compare them when you have time:"
    sed 's/^/      /' <<<"$new"
  fi
}

# =============================================================================================
es_start() {
  echo "  Starting Elasticsearch (systemctl waits until the node is ready) ..."
  systemctl start elasticsearch || die "Elasticsearch did not start: tail -n 100 /var/log/elasticsearch/$CLUSTER_NAME.log
  Replica allocation may still be paused. After the fix, run ./upgrade.sh again: it finishes the job."
  pass "Elasticsearch started"
}

# After the node is up again: it rejoins, allocation goes back on, the shards recover
es_after_start() {
  back() { es_req GET "/_cat/nodes?h=name,version" && awk -v n="$NODE_NAME" -v w="$WANT" '$1 == n && $2 == w' <<<"$ES_BODY" | grep -q .; }
  wait_for 300 "$NODE_NAME to be in the cluster with $WANT" back ||
    die "$NODE_NAME is not back. Look in /var/log/elasticsearch/$CLUSTER_NAME.log, then run ./upgrade.sh again."
  pass "$NODE_NAME is in the cluster, running $WANT"
  if es_req PUT /_cluster/settings -H 'Content-Type: application/json' \
    -d '{"persistent":{"cluster.routing.allocation.enable":null}}'; then
    pass "Shard allocation is on"
  else
    die "Could not turn allocation back on (HTTP $ES_CODE): $ES_BODY"
  fi
  # Green is the goal. While versions are mixed, a replica cannot go to a node older than its primary,
  # so "yellow with nothing moving" is the normal end state until the last node is done.
  settled() {
    es_req GET /_cluster/health || return 1
    local s i r
    s=$(json_get status <<<"$ES_BODY")
    i=$(json_get initializing_shards <<<"$ES_BODY")
    r=$(json_get relocating_shards <<<"$ES_BODY")
    [ "$s" = green ] && return 0
    es_req GET "/_cat/nodes?h=version" || return 1
    [ "$s" = yellow ] && [ "$i" = 0 ] && [ "$r" = 0 ] && [ "$(sort -u <<<"$ES_BODY" | wc -l)" -gt 1 ]
  }
  wait_for 1800 "the shards to recover" settled ||
    warn "Recovery still runs after 30 minutes. Watch GET _cat/recovery?active_only=true&v before the next node."
  es_req GET /_cluster/health
  local s
  s=$(json_get status <<<"$ES_BODY")
  if [ "$s" = green ]; then pass "Cluster is green"
  else info "Cluster is $s: normal while other nodes still run the old version"; fi
}

upgrade_es() {
  ES_BASE=https://$NODE_IP:9200
  if [ "$HAVE" = "$WANT" ]; then
    info "The package is already $WANT. Making sure this node finished its upgrade."
    [ "$DRY" = yes ] && return
    systemctl is-active -q elasticsearch || es_start
    need_elastic_password
    es_after_start
    return
  fi
  need_elastic_password

  step "Before"
  es_req GET "/_cat/nodes?h=name,version,master&s=name" || die "Cannot read the nodes (HTTP $ES_CODE)"
  local nodes=$ES_BODY status me_master old_others mixed plugins
  sed 's/^/      /' <<<"$nodes"
  mixed=no
  [ "$(awk '{print $2}' <<<"$nodes" | sort -u | wc -l)" -gt 1 ] && mixed=yes
  es_req GET /_cluster/health
  status=$(json_get status <<<"$ES_BODY")
  if [ "$status" = green ]; then pass "Cluster is green"
  elif [ "$status" = yellow ] && [ "$mixed" = yes ]; then pass "Cluster is yellow, which is normal in the middle of a rolling upgrade"
  else fail "Cluster is $status. Upgrade a green cluster only: GET _cluster/allocation/explain tells what is wrong."; fi
  me_master=$(awk -v n="$NODE_NAME" '$1 == n {print $3}' <<<"$nodes")
  old_others=$(awk -v n="$NODE_NAME" -v w="$WANT" '$1 != n && $2 != w {print $1}' <<<"$nodes" | tr '\n' ' ')
  if [ "$me_master" = '*' ] && [ -n "$old_others" ]; then
    fail "$NODE_NAME is the elected master: upgrade it LAST. First: $old_others"
  else
    pass "Order is right (the elected master goes last)"
  fi
  plugins=$(/usr/share/elasticsearch/bin/elasticsearch-plugin list 2>/dev/null | tr '\n' ' ')
  if [ -n "$plugins" ]; then fail "Plugins installed ($plugins): they must be upgraded with the node; this script does not."
  else pass "No plugins to upgrade"; fi
  [ "$DRY" = yes ] && return
  stop_if_failed

  step "Upgrade"
  if es_req PUT /_cluster/settings -H 'Content-Type: application/json' \
    -d '{"persistent":{"cluster.routing.allocation.enable":"primaries"}}'; then
    pass "Replica allocation paused (the other nodes do not start copying shards)"
  else
    die "Could not pause allocation (HTTP $ES_CODE): $ES_BODY"
  fi
  if es_req POST /_flush; then pass "Flushed"; else warn "Flush answered HTTP $ES_CODE (not critical)"; fi
  upgrade_rpm elasticsearch
  es_start
  es_after_start
}

# =============================================================================================
upgrade_kibana() {
  ES_CA_FILE=/etc/kibana/certs/http_ca.crt
  need_elastic_password
  kibana_on_new() {
    local out
    out=$(curl -s --max-time 10 -K <(_curl_auth) http://127.0.0.1:5601/api/status)
    [ "$(json_get status.overall.level <<<"$out")" = available ] && [ "$(json_get version.number <<<"$out")" = "$WANT" ]
  }
  if [ "$HAVE" = "$WANT" ]; then
    [ "$DRY" = yes ] && return
    systemctl is-active -q kibana || systemctl start kibana
  else
    es_req GET "/_cat/nodes?h=version"
    if [ "$(sort -u <<<"$ES_BODY")" = "$ES_VERSION" ]; then pass "Every Elasticsearch node runs $ES_VERSION"
    else fail "Upgrade every Elasticsearch node first (versions now: $(sort -u <<<"$ES_BODY" | tr '\n' ' '))"; fi
    [ "$DRY" = yes ] && return
    stop_if_failed
    step "Upgrade"
    upgrade_rpm kibana
    systemctl start kibana && pass "Kibana started (saved-object migrations can take a few minutes)"
  fi
  wait_for 600 "Kibana $WANT to be available" kibana_on_new || die "Kibana is not available: tail -n 30 /var/log/kibana/kibana.log"
  pass "Kibana $WANT is available"
}

# =============================================================================================
upgrade_logstash() {
  main_running() { curl -s --max-time 5 http://127.0.0.1:9600/_node/pipelines/main | grep -q '"main"'; }
  if [ "$HAVE" = "$WANT" ]; then
    [ "$DRY" = yes ] && return
    systemctl is-active -q logstash || systemctl start logstash
  else
    info "Events in flight wait in the disk queue while Logstash is stopped; Beats senders retry."
    [ "$DRY" = yes ] && return
    step "Upgrade"
    upgrade_rpm logstash
    systemctl start logstash && pass "Logstash started"
  fi
  wait_for 300 "pipeline main to run" main_running || die "The pipeline did not start: tail -n 50 /var/log/logstash/logstash-plain.log"
  pass "Pipeline main is running"
}

# =============================================================================================
case $ROLE in
  es) upgrade_es ;;
  kibana) upgrade_kibana ;;
  logstash) upgrade_logstash ;;
esac

if [ "$DRY" = yes ]; then
  summary
  exit $?
fi
summary || exit 1
echo
echo "Running the checks for this VM:"
export ELASTIC_PASSWORD
exec bash "$(dirname "$0")/check.sh"
