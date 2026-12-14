#!/usr/bin/env bash
# finish-es.sh - after the LAST Elasticsearch node: close the rolling upgrade. Run once, on any server.
#
# Usage: ./finish-es.sh [--yes]
#
#   1. checks that every node runs TARGET_VERSION
#   2. shard allocation back to "all" (in case a run stopped half-way), waits for green
#   3. machine learning upgrade mode off, if upgrade-es-node.sh turned it on
#   4. archived settings (settings the new version no longer knows): lists them and offers to remove them
#   5. the health report and the deprecation API, for your records
# Then: ./cluster-state-encryption.sh add on every node, and Kibana.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
load_env
[ "${1:-}" = --yes ] && ASSUME_YES=yes
need_password

step "1. Versions"
es_plan || die "Cannot read the nodes (HTTP $ES_CODE): $ES_BODY"
print_plan
left=$(awk -F'\t' '$9 == "todo" {printf "%s ", $3}' <<<"$PLAN")
[ -z "$left" ] || die "Not every node runs $TARGET_VERSION yet: $left
  Run ./upgrade-es-node.sh on them first (./plan.sh shows the order)."
pass "Every node runs $TARGET_VERSION"

step "2. Shard allocation and health"
if es_json PUT /_cluster/settings '{"persistent":{"cluster.routing.allocation.enable":null}}'; then pass "Shard allocation: all"
else fail "Could not reset cluster.routing.allocation.enable (HTTP $ES_CODE): $ES_BODY"; fi
green() { es_req GET /_cluster/health && [ "$(json_get status <<<"$ES_BODY")" = green ]; }
if WAIT_STEP=10 wait_for 3600 "green" green; then pass "Cluster is green"
else fail "Not green after an hour: GET _cluster/allocation/explain says why"; fi

step "3. Machine learning"
if es_req GET /_ml/info; then
  if [ "$(json_get upgrade_mode <<<"$ES_BODY")" = true ]; then
    if ES_TIMEOUT=660 es_req POST '/_ml/set_upgrade_mode?enabled=false&timeout=10m'; then pass "Upgrade mode off: jobs and datafeeds run again"
    else fail "Could not turn ML upgrade mode off (HTTP $ES_CODE): $ES_BODY"; fi
  else
    pass "ML upgrade mode is off"
  fi
fi
if es_req GET '/_ml/trained_models/_stats?allow_no_match=true&filter_path=trained_model_stats.model_id,trained_model_stats.deployment_stats.state'; then
  while IFS=$'\t' read -r id st; do
    [ -n "$id" ] || continue
    if [ "$st" = started ]; then pass "Model deployment $id: started"; else warn "Model deployment $id: $st (it may still be starting: ./postcheck.sh checks again)"; fi
  done < <(py 'print("\n".join("%s\t%s" % (m["model_id"], m["deployment_stats"].get("state")) for m in (d or {}).get("trained_model_stats", []) if "deployment_stats" in m))' <<<"$ES_BODY")
fi

step "4. Archived settings"
es_req GET '/_cluster/settings?flat_settings=true'
archived=$(py 'print(" ".join(k for s in ("persistent", "transient") for k in (d or {}).get(s, {}) if k.startswith("archived.")))' <<<"$ES_BODY")
if [ -z "$archived" ]; then pass "No archived cluster settings"
else
  warn "Archived cluster settings (the new version ignores them): $archived"
  if confirm "  Remove them?"; then
    es_json PUT /_cluster/settings '{"persistent":{"archived.*":null},"transient":{"archived.*":null}}' &&
      pass "Archived cluster settings removed" || fail "Could not remove them (HTTP $ES_CODE): $ES_BODY"
  fi
fi
es_req GET '/*/_settings?flat_settings=true&filter_path=**.settings.archived*'
indices=$(py 'print(" ".join(sorted((d or {}).keys())))' <<<"$ES_BODY")
if [ -z "$indices" ]; then pass "No archived index settings"
else
  warn "Indices with archived settings: $indices"
  if confirm "  Remove the archived settings from these indices?"; then
    for i in $indices; do
      es_json PUT "/$i/_settings" '{"archived.*":null}' && pass "$i: removed" || fail "$i: HTTP $ES_CODE $ES_BODY"
    done
  fi
fi

step "5. Health report and deprecations"
if es_req GET '/_health_report?verbose=false'; then
  py '
print("      overall: %s" % d.get("status"))
for name, ind in sorted(d.get("indicators", {}).items()):
    if ind.get("status") != "green":
        print("      %-28s %-8s %s" % (name, ind.get("status"), ind.get("symptom", "")[:110]))
' <<<"$ES_BODY"
  st=$(json_get status <<<"$ES_BODY")
  [ "$st" = green ] && pass "Health report: green" || warn "Health report: $st (see the lines above; cluster_state_encryption is the next step)"
fi
if es_req GET /_migration/deprecations; then
  n=$(py '
n = 0
def walk(x):
    global n
    if isinstance(x, dict):
        n += 1 if ("level" in x and "message" in x and x["level"] == "critical") else 0
        [walk(v) for v in x.values()]
    elif isinstance(x, list):
        [walk(v) for v in x]
walk(d)
print(n)
' <<<"$ES_BODY")
  info "Deprecation API: $n critical item(s) for the next major version (Kibana -> Upgrade Assistant lists them)"
fi

echo
info "Next: on EVERY Elasticsearch node  ./cluster-state-encryption.sh add"
info "then on one node                   ./cluster-state-encryption.sh reload"
summary
