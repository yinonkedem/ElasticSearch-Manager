#!/usr/bin/env bash
# plan.sh - the upgrade order of the Elasticsearch nodes, which are done, and which one is next.
# Read-only: run it on any server, as often as you like.
#
# Usage: ./plan.sh
#
# The order is Elastic's: data nodes by tier (frozen, cold, warm, hot, other data), then the nodes
# that are neither data nor master-eligible (ml, ingest, coordinating), then the master-eligible nodes;
# in each group the elected master goes last. A node with several roles goes in the first group that
# applies, so in a cluster where every node has every role they are all "data", and the elected master
# goes last. Then Kibana (every Kibana server stopped first), then Logstash.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
load_env
need_password

step "Elasticsearch: $FROM_VERSION -> $TARGET_VERSION (through $ES_BASE)"
es_plan || die "Cannot read the nodes (HTTP $ES_CODE): $ES_BODY"
print_plan
todo=$(awk -F'\t' '$9 == "todo"' <<<"$PLAN" | wc -l)
total=$(wc -l <<<"$PLAN")

es_req GET /_cluster/health && echo && info "Health: $(json_get status <<<"$ES_BODY"), $(json_get initializing_shards <<<"$ES_BODY") shards initializing, $(json_get relocating_shards <<<"$ES_BODY") relocating, $(json_get unassigned_shards <<<"$ES_BODY") unassigned"
es_req GET '/_cluster/settings?flat_settings=true&filter_path=*.cluster.routing.allocation.enable'
alloc=$(py 'print((d or {}).get("persistent", {}).get("cluster.routing.allocation.enable", "all (default)"))' <<<"$ES_BODY")
info "Shard allocation: $alloc"
es_req GET /_ml/info && info "Machine learning upgrade mode: $(json_get upgrade_mode <<<"$ES_BODY")"

echo
if [ "$todo" -gt 0 ]; then
  next=$(awk -F'\t' '$9 == "todo" {print $3; exit}' <<<"$PLAN")
  info "$((total - todo)) of $total nodes done. Next: $next  ->  on that server: ./upgrade-es-node.sh"
else
  info "Every Elasticsearch node runs $TARGET_VERSION."
  info "Next, on one node: ./finish-es.sh   then on every node: ./cluster-state-encryption.sh add"
fi

[ "${#KIBANA_HOSTS[@]}" -gt 0 ] || exit 0
step "Kibana (each must be stopped before the first one is upgraded)"
for h in "${KIBANA_HOSTS[@]}"; do
  if tcp_open "$h" "$KIBANA_PORT"; then info "$h:$KIBANA_PORT answers (running)"
  else info "$h:$KIBANA_PORT does not answer (stopped)"; fi
done
