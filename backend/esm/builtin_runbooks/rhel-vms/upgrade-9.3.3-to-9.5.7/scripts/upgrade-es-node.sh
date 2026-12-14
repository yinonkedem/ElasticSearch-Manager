#!/usr/bin/env bash
# upgrade-es-node.sh - upgrade the Elasticsearch node on this server to TARGET_VERSION (rolling upgrade).
# Run as root, ONE node at a time, in the order plan.sh shows; wait for the end of one before the next.
#
# Usage: ./upgrade-es-node.sh [--dry-run] [--yes]
#   --dry-run   only the checks: is it this node's turn, is the cluster healthy, is the package good
#   --yes       do not ask before stopping the node
#
# The steps are Elastic's rolling upgrade, for this node:
#   1. checks: package checksum, cluster health, the order (the elected master goes last), plugins
#   2. machine learning upgrade mode on (only if there are anomaly jobs or datafeeds; finish-es.sh turns it off)
#   3. data nodes: replica allocation paused ("primaries"), so the others do not start copying shards
#   4. flush, stop Elasticsearch, rpm -U the new package (your config files are kept), plugins
#   5. start, wait until the node is back in the cluster with the new version
#   6. allocation back on, wait until the shards have recovered
# Stopped half-way? Fix the cause and run it again: it finds where it stopped and finishes the job.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
need_root
load_env
DRY=no
for arg in "$@"; do
  case $arg in
    --dry-run) DRY=yes ;;
    --yes) ASSUME_YES=yes ;;
    -h | --help) sed -n '2,20p' "$0"; exit 0 ;;
    *) die "Unknown argument '$arg'. Use: ./upgrade-es-node.sh [--dry-run] [--yes]" ;;
  esac
done

WANT=$TARGET_VERSION
HAVE=$(installed_version elasticsearch)
[ -n "$HAVE" ] || die "Elasticsearch is not installed on this server."
ME=$(es_local_host) || die "None of ES_HOSTS in env.sh is this server ($(local_ips | tr '\n' ' ')). Add it to ES_HOSTS."
PLUGIN_BIN=/usr/share/elasticsearch/bin/elasticsearch-plugin

step "Elasticsearch on $(hostname) ($ME): $HAVE -> $WANT"
if [ "$HAVE" != "$WANT" ]; then
  ver_ge "$WANT" "$HAVE" || die "$WANT is older than $HAVE: Elastic does not support downgrades."
  [ "$(ver_major "$HAVE")" = "$(ver_major "$WANT")" ] || die "$HAVE -> $WANT is a major upgrade: not what this runbook covers."
  verify_package elasticsearch
  stop_if_failed
fi

# The API calls go to ANOTHER node: this one is about to stop
need_password --not-local
NODE_NAME=$(es_local_node_name)
info "Node name $NODE_NAME; the scripts talk to the cluster through $ES_BASE"

es_start() {
  echo "  Starting Elasticsearch (systemctl waits until the node is ready; up to 15 minutes) ..."
  systemctl start elasticsearch ||
    die "Elasticsearch did not start: journalctl -u elasticsearch -n 50 and the log in /var/log/elasticsearch/.
  Replica allocation may still be paused. After the fix, run ./upgrade-es-node.sh again: it finishes the job."
  pass "Elasticsearch started"
}

# After the start: the node rejoins, allocation goes back on, the shards recover
after_start() {
  back() { es_req GET "/_cat/nodes?h=name,version" && awk -v n="$NODE_NAME" -v w="$WANT" '$1 == n && $2 == w' <<<"$ES_BODY" | grep -q .; }
  wait_for 600 "$NODE_NAME to be in the cluster with $WANT" back ||
    die "$NODE_NAME is not back after 10 minutes. Look in /var/log/elasticsearch/, then run ./upgrade-es-node.sh again."
  pass "$NODE_NAME is in the cluster, running $WANT"
  if es_json PUT /_cluster/settings '{"persistent":{"cluster.routing.allocation.enable":null}}'; then
    pass "Shard allocation is back on (all)"
  else
    die "Could not turn allocation back on (HTTP $ES_CODE): $ES_BODY"
  fi
  # Green is the goal. While versions are mixed, a replica cannot be placed on a node older than its
  # primary, so "yellow with nothing moving" is the normal end state until the last node is done.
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
  WAIT_STEP=10 wait_for 3600 "the shards to recover (green, or yellow while versions are mixed)" settled ||
    warn "Recovery still runs after an hour. Watch GET _cat/recovery?active_only=true&v and wait for it before the next node."
  es_req GET /_cluster/health
  local s
  s=$(json_get status <<<"$ES_BODY")
  if [ "$s" = green ]; then pass "Cluster is green"
  else info "Cluster is $s: normal while other nodes still run $HAVE (replicas wait for a node with the new version)"; fi
  es_plan && print_plan
  if ! awk -F'\t' '$9 == "todo"' <<<"$PLAN" | grep -q .; then
    echo
    info "That was the last node. Next, on any Elasticsearch node: ./finish-es.sh"
  else
    echo
    info "Next node: $(awk -F'\t' '$9 == "todo" {print $3; exit}' <<<"$PLAN"). Run ./upgrade-es-node.sh on it."
  fi
}

# ---------------------------------------------------------------------------------------------
if [ "$HAVE" = "$WANT" ]; then
  info "The package is already $WANT. Making sure this node finished its upgrade."
  [ "$DRY" = yes ] && { summary; exit $?; }
  systemctl is-active -q elasticsearch || es_start
  after_start
  summary
  exit $?
fi

step "Before"
es_plan || die "Cannot read the nodes (HTTP $ES_CODE): $ES_BODY"
print_plan
row=$(awk -F'\t' -v n="$NODE_NAME" '$3 == n' <<<"$PLAN")
IS_DATA=yes
RESUME=no
if [ -n "$row" ]; then
  IS_DATA=$(cut -f8 <<<"$row")
  wait_names=$(plan_wait_for "$NODE_NAME")
  if [ -z "$wait_names" ]; then pass "It is $NODE_NAME's turn ($(cut -f2 <<<"$row") node$([ "$(cut -f7 <<<"$row")" = '*' ] && echo ', the elected master'))"
  else fail "Not $NODE_NAME's turn yet. Upgrade these first: $wait_names(./plan.sh shows the order)"; fi
elif systemctl is-active -q elasticsearch; then
  fail "$NODE_NAME runs but is not in the cluster: look in /var/log/elasticsearch/ first"
else
  warn "$NODE_NAME is stopped and not in the cluster (a run that stopped half-way?): it will be upgraded and started"
  RESUME=yes
fi
nversions=$(es_versions | wc -l)
es_req GET /_cluster/health
status=$(json_get status <<<"$ES_BODY")
if [ "$status" = green ]; then pass "Cluster is green"
elif [ "$status" = yellow ] && [ "$nversions" -gt 1 ]; then pass "Cluster is yellow, which is normal in the middle of a rolling upgrade"
elif [ "$status" = yellow ] && [ "$RESUME" = yes ]; then pass "Cluster is yellow: this node's shards wait for it to come back"
else fail "Cluster is $status. Upgrade a node only when the cluster is green: GET _cluster/allocation/explain says why"; fi
[ "$(json_get relocating_shards <<<"$ES_BODY")" = 0 ] && [ "$(json_get initializing_shards <<<"$ES_BODY")" = 0 ] ||
  fail "Shards are still recovering from the last node: wait until ./plan.sh shows 0 initializing and 0 relocating"
[ "$nversions" -le 2 ] || fail "The cluster runs $nversions versions ($(es_versions | tr '\n' ' ')): never more than 2 during an upgrade"

plugins=$("$PLUGIN_BIN" list 2>/dev/null)
missing=''
for p in $plugins; do [ -f "$PLUGIN_DIR/$p-$WANT.zip" ] || missing+="$p "; done
if [ -z "$plugins" ]; then pass "No plugins to upgrade"
elif [ -z "$missing" ]; then pass "Plugins $(words "$plugins"): their $WANT .zip files are in $PLUGIN_DIR"
else fail "Plugins must be upgraded with the node. Missing in $PLUGIN_DIR: ${missing% } (<name>-$WANT.zip)"; fi
free=$(gb_free /usr/share)
[ "${free:-0}" -ge 2 ] && pass "/usr/share: $free GB free" || fail "/usr/share: only ${free:-?} GB free; the package needs about 2 GB"
grep -qE '^[[:space:]]*RESTART_ON_UPGRADE=true' /etc/sysconfig/elasticsearch 2>/dev/null &&
  warn "RESTART_ON_UPGRADE=true in /etc/sysconfig/elasticsearch: RPM will start the node by itself after rpm -U"

ML_PAUSE=no
if es_req GET /_ml/info && [ "$(json_get upgrade_mode <<<"$ES_BODY")" != true ]; then
  es_req GET '/_ml/anomaly_detectors?allow_no_match=true&filter_path=count' && jobs=$(json_get count <<<"$ES_BODY")
  es_req GET '/_ml/datafeeds?allow_no_match=true&filter_path=count' && feeds=$(json_get count <<<"$ES_BODY")
  if [ "${jobs:-0}" -gt 0 ] || [ "${feeds:-0}" -gt 0 ]; then
    ML_PAUSE=yes
    info "${jobs:-0} anomaly jobs and ${feeds:-0} datafeeds: machine learning upgrade mode goes on before the stop"
  fi
elif [ "$(json_get upgrade_mode <<<"$ES_BODY")" = true ]; then
  info "Machine learning upgrade mode is already on (finish-es.sh turns it off after the last node)"
fi
if [ "$nversions" -eq 1 ] && [ -n "$SNAPSHOT_REPO" ]; then
  if es_req GET "/_snapshot/$SNAPSHOT_REPO/_all?sort=start_time&order=desc&size=1&verbose=false" &&
    py 'import time; s=[x for x in d.get("snapshots",[]) if x.get("state")=="SUCCESS"]; sys.exit(0 if s and time.time()*1000-s[0]["start_time_in_millis"] < 86400000 else 1)' <<<"$ES_BODY"; then
    pass "A successful snapshot from the last 24 hours is in '$SNAPSHOT_REPO'"
  else
    warn "No successful snapshot from the last 24 hours in '$SNAPSHOT_REPO'. This is the first node: run ./snapshot.sh first"
  fi
fi

if [ "$DRY" = yes ]; then
  echo
  info "Dry run: nothing changed."
  summary
  exit $?
fi
stop_if_failed
echo
confirm "Upgrade $NODE_NAME to $WANT now? Elasticsearch on this server stops for a few minutes." || { echo "Nothing changed."; exit 1; }

step "Upgrade"
if [ "$ML_PAUSE" = yes ]; then
  if ES_TIMEOUT=660 es_req POST '/_ml/set_upgrade_mode?enabled=true&timeout=10m'; then pass "Machine learning upgrade mode on (jobs and datafeeds paused)"
  else die "Could not turn on ML upgrade mode (HTTP $ES_CODE): $ES_BODY"; fi
fi
if [ "$IS_DATA" = yes ]; then
  if es_json PUT /_cluster/settings '{"persistent":{"cluster.routing.allocation.enable":"primaries"}}'; then
    pass "Replica allocation paused (the other nodes do not start copying this node's shards)"
  else
    die "Could not pause allocation (HTTP $ES_CODE): $ES_BODY"
  fi
fi
if ES_TIMEOUT=300 es_req POST /_flush; then pass "Flushed (faster recovery)"; else warn "Flush answered HTTP $ES_CODE (not critical)"; fi
systemctl stop elasticsearch || die "Could not stop Elasticsearch"
pass "Elasticsearch stopped"
rpm_upgrade elasticsearch
for p in $plugins; do
  "$PLUGIN_BIN" remove "$p" >/dev/null 2>&1
  if "$PLUGIN_BIN" install --batch "file://$PLUGIN_DIR/$p-$WANT.zip" >>"$LOG_DIR/plugins.log" 2>&1; then pass "Plugin $p $WANT installed"
  else die "Plugin $p did not install (see $LOG_DIR/plugins.log). Fix it, then run ./upgrade-es-node.sh again."; fi
done
es_start
after_start
summary
