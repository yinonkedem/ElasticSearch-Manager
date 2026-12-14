#!/usr/bin/env bash
# postcheck.sh - checks after the upgrade. Read-only. Run as root on EVERY server.
#
# Usage: ./postcheck.sh [cluster]
#   ./postcheck.sh           this server (version, service, its own checks) and, on the first node of
#                            ES_HOSTS, the whole cluster
#   ./postcheck.sh cluster   only the cluster checks, from any server
#
# The cluster checks: every node on TARGET_VERSION, green, allocation on, ML upgrade mode off, model
# deployments started, cluster state encryption on every node, the health report, archived settings.
# Exit code 0 = no FAIL. The upgrade is done when every server says "0 failed".
set -uo pipefail
. "$(dirname "$0")/lib.sh"
load_env
MODE=${1:-auto}
case $MODE in
  auto | cluster) ;;
  -h | --help) sed -n '2,12p' "$0"; exit 0 ;;
  *) die "Unknown argument '$MODE'. Use: ./postcheck.sh  or  ./postcheck.sh cluster" ;;
esac
[ "$MODE" = auto ] && need_root

service_checks() {  # service_checks UNIT
  local have
  have=$(installed_version "$1")
  if [ "$have" = "$TARGET_VERSION" ]; then pass "$1 $have installed"; else fail "$1 ${have:-not} installed, not $TARGET_VERSION"; fi
  if systemctl is-active -q "$1"; then pass "$1 is running"; else fail "$1 is not running (journalctl -u $1 -n 50)"; fi
  if systemctl is-enabled -q "$1" 2>/dev/null; then pass "$1 starts at boot"; else warn "$1 does not start at boot (systemctl enable $1)"; fi
  local new
  new=$(find "/etc/$1" -maxdepth 3 -name '*.rpmnew' 2>/dev/null)
  [ -n "$new" ] && info "New default config files from the package, to compare with yours: $(words "$new")"
}

check_es_local() {
  local me name
  step "Elasticsearch on this server"
  service_checks elasticsearch
  me=$(es_local_host) || { warn "None of ES_HOSTS is this server"; return; }
  if ES_TO=$(es_url "$me") es_req GET '/_nodes/_local?filter_path=nodes.*.name,nodes.*.version'; then
    name=$(py 'n = next(iter(d["nodes"].values())); print(n["name"], n["version"])' <<<"$ES_BODY")
    [ "${name##* }" = "$TARGET_VERSION" ] && pass "Node ${name% *} answers on $me:$ES_PORT with $TARGET_VERSION" || fail "Node on $me runs ${name##* }"
  else
    fail "This node does not answer on $me:$ES_PORT (HTTP $ES_CODE)"
  fi
}

check_kibana_local() {
  local yml=/etc/kibana/kibana.yml host port scheme tls=() out level ver
  step "Kibana on this server"
  service_checks kibana
  host=$(yml_value "$yml" server.host)
  case $host in '' | localhost | 0.0.0.0 | '::') host=127.0.0.1 ;; esac
  port=$(yml_value "$yml" server.port)
  scheme=http
  [ "$(yml_value "$yml" server.ssl.enabled)" = true ] && { scheme=https; tls=(-k); }
  out=$(curl -s --max-time 10 "${tls[@]}" -K <(_curl_auth) "$scheme://$(url_host "$host"):${port:-5601}$(yml_value "$yml" server.basePath)/api/status")
  level=$(json_get status.overall.level <<<"$out")
  ver=$(json_get version.number <<<"$out")
  if [ "$level" = available ] && [ "$ver" = "$TARGET_VERSION" ]; then pass "Kibana $ver is available"
  else fail "Kibana status: ${level:-no answer} ${ver}"; fi
}

check_logstash_local() {
  local yml=/etc/logstash/logstash.yml host port out ver
  step "Logstash on this server"
  service_checks logstash
  host=$(yml_value "$yml" api.http.host)
  case $host in '' | 0.0.0.0 | localhost) host=127.0.0.1 ;; esac
  port=$(yml_value "$yml" api.http.port)
  port=${port%%-*}
  out=$(curl -s --max-time 10 "http://$(url_host "$host"):${port:-9600}/_node/stats/pipelines?filter_path=version,status,pipelines.*.events" 2>/dev/null)
  ver=$(json_get version <<<"$out")
  if [ "$ver" = "$TARGET_VERSION" ]; then pass "Logstash API answers with $ver (status $(json_get status <<<"$out"))"
  else fail "Logstash API: ${ver:-no answer} (expected $TARGET_VERSION)"; return; fi
  py '
for pid, p in sorted((d or {}).get("pipelines", {}).items()):
    e = p.get("events", {})
    print("      pipeline %-20s in %-10s out %-10s" % (pid, e.get("in", 0), e.get("out", 0)))
' <<<"$out"
}

check_cluster() {
  local left st alloc
  step "The cluster (through $ES_BASE)"
  es_plan || { fail "Cannot read the nodes (HTTP $ES_CODE)"; return; }
  print_plan
  left=$(awk -F'\t' '$9 == "todo" {printf "%s ", $3}' <<<"$PLAN")
  [ -z "$left" ] && pass "Every node runs $TARGET_VERSION" || fail "Still on the old version: $left"
  [ "$(wc -l <<<"$PLAN")" = "${#ES_HOSTS[@]}" ] && pass "$(wc -l <<<"$PLAN") nodes, as in ES_HOSTS" || warn "$(wc -l <<<"$PLAN") nodes in the cluster, ${#ES_HOSTS[@]} in ES_HOSTS"
  es_req GET /_cluster/health
  st=$(json_get status <<<"$ES_BODY")
  [ "$st" = green ] && pass "Health: green" || fail "Health: $st (GET _cluster/allocation/explain)"
  es_req GET '/_cluster/settings?flat_settings=true'
  alloc=$(py 'print((d or {}).get("persistent", {}).get("cluster.routing.allocation.enable", ""))' <<<"$ES_BODY")
  [ -z "$alloc" ] || [ "$alloc" = all ] && pass "Shard allocation: all" || fail "cluster.routing.allocation.enable is '$alloc': ./finish-es.sh resets it"
  py 'sys.exit(0 if any(k.startswith("archived.") for s in ("persistent", "transient") for k in (d or {}).get(s, {})) else 1)' <<<"$ES_BODY" &&
    warn "Archived cluster settings remain: ./finish-es.sh removes them"
  if es_req GET /_ml/info; then
    [ "$(json_get upgrade_mode <<<"$ES_BODY")" = true ] && fail "ML upgrade mode is still on: ./finish-es.sh turns it off" || pass "ML upgrade mode is off"
  fi
  if es_req GET '/_ml/trained_models/_stats?allow_no_match=true&filter_path=trained_model_stats.model_id,trained_model_stats.deployment_stats.state'; then
    while IFS=$'\t' read -r id mst; do
      [ -n "$id" ] || continue
      [ "$mst" = started ] && pass "Model deployment $id: started" || warn "Model deployment $id: $mst"
    done < <(py 'print("\n".join("%s\t%s" % (m["model_id"], m["deployment_stats"].get("state")) for m in (d or {}).get("trained_model_stats", []) if "deployment_stats" in m))' <<<"$ES_BODY")
  fi
  if es_req GET '/_inference/_all'; then
    py 'print(" ".join(e.get("inference_id", "?") for e in (d or {}).get("endpoints", []) if not e.get("inference_id", "").startswith(".")))' <<<"$ES_BODY" |
      { read -r eps; [ -n "$eps" ] && info "Inference endpoints: $eps"; }
  fi
  if es_req GET '/_health_report?verbose=false'; then
    st=$(json_get status <<<"$ES_BODY")
    py '
for name, ind in sorted(d.get("indicators", {}).items()):
    if ind.get("status") != "green":
        print("      %-28s %-8s %s" % (name, ind.get("status"), ind.get("symptom", "")[:110]))
' <<<"$ES_BODY"
    [ "$st" = green ] && pass "Health report: green" || warn "Health report: $st (the lines above)"
  fi
  encryption_check
}

first_es=$(es_local_host || true)
if [ "$MODE" = auto ]; then
  products=$(installed_products)
  [ -n "$products" ] || die "Neither Elasticsearch, Kibana nor Logstash is installed here."
  need_password
  case " $products " in *" elasticsearch "*) check_es_local ;; esac
  case " $products " in *" kibana "*) check_kibana_local ;; esac
  case " $products " in *" logstash "*) check_logstash_local ;; esac
  if [ -n "$first_es" ] && [ "$first_es" = "${ES_HOSTS[0]}" ]; then check_cluster
  else info "The cluster checks run on ${ES_HOSTS[0]} (the first of ES_HOSTS), or here with: ./postcheck.sh cluster"; fi
else
  need_password
  check_cluster
fi
summary
