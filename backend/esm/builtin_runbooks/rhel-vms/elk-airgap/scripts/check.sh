#!/usr/bin/env bash
# check.sh - health checks after the install, after an upgrade, and any time you wonder.
#
#   ./check.sh            this VM's service (Elasticsearch, Kibana or Logstash) + the cluster. Run as root.
#   ./check.sh cluster    only the cluster, from any VM or the jump host that has http_ca.crt
#
# It asks for the elastic password once. To skip the question, set it in your root shell first:
#   read -rs ELASTIC_PASSWORD; export ELASTIC_PASSWORD
# Exit code 0 = no FAIL.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
load_env
MODE=${1:-auto}
case $MODE in
  auto | cluster) ;;
  -h | --help) sed -n '2,10p' "$0"; exit 0 ;;
  *) die "Unknown argument '$MODE'. Use: ./check.sh  or  ./check.sh cluster" ;;
esac
detect_role || ROLE=other
[ "$MODE" = auto ] && [ "$ROLE" != other ] && need_root

service_checks() {  # service_checks UNIT RPM WANT_VERSION
  if systemctl is-active -q "$1"; then pass "$1 is running"; else fail "$1 is not running (journalctl -u $1 -n 50)"; fi
  if systemctl is-enabled -q "$1" 2>/dev/null; then pass "$1 starts at boot"; else warn "$1 does not start at boot (systemctl enable $1)"; fi
  local have
  have=$(installed_version "$2")
  if [ "$have" = "$3" ]; then pass "$2 $have installed"; else warn "$2 ${have:-not} installed, env.sh says $3"; fi
}

tls_to_es() {  # tls_to_es CA: each node's HTTP certificate is trusted and names its IP
  local ip
  command -v openssl >/dev/null || { warn "openssl missing: TLS not checked"; return; }
  for ip in "${ES_IPS[@]}"; do
    if tls_verify "$ip" 9200 "$1"; then pass "TLS to $ip:9200 verified (CA and IP match)"
    else fail "TLS to $ip:9200: ${TLS_RESULT:-no answer}"; fi
  done
}

# ---------------------------------------------------------------------------------------------
check_es_local() {
  step "Elasticsearch on this VM: $NODE_NAME ($NODE_IP)"
  service_checks elasticsearch elasticsearch "$ES_VERSION"
  if port_listening 9200; then pass "Port 9200 (HTTP) listening"; else fail "Port 9200 not listening"; fi
  # Java often listens on an IPv6 socket, so ss shows the IP as [::ffff:10.0.0.11]:9300: accept both forms
  if ss -Hltn 'sport = :9300' | awk '{print $4}' | grep -qE "(^|:)$NODE_IP]?:9300$"; then pass "Port 9300 (transport) listening on $NODE_IP"
  else fail "Port 9300 is not listening on $NODE_IP"; fi
  local yml=/etc/elasticsearch/elasticsearch.yml mmc swap_kb fds
  if yml_active "$yml" cluster.initial_master_nodes >/dev/null; then
    warn "cluster.initial_master_nodes is still set: once all nodes have joined, run ./finish-cluster.sh on this node"
  else
    pass "cluster.initial_master_nodes is not set"
  fi
  mmc=$(sysctl -n vm.max_map_count)
  if [ "$mmc" -ge 1048576 ]; then pass "vm.max_map_count = $mmc"
  elif [ "$mmc" -ge 262144 ]; then warn "vm.max_map_count = $mmc (Elastic recommends 1048576; run prepare-os.sh)"
  else fail "vm.max_map_count = $mmc"; fi
  swap_kb=$(awk '/^SwapTotal:/ {print $2}' /proc/meminfo)
  if [ "$swap_kb" -eq 0 ]; then pass "Swap is off"; else warn "Swap is on ($((swap_kb / 1024)) MB)"; fi
  if es_req GET "/_nodes/_local/stats/process?filter_path=nodes.*.process.max_file_descriptors"; then
    fds=$("$PY" -c 'import json, sys
n = json.load(sys.stdin).get("nodes", {})
print(next(iter(n.values()))["process"]["max_file_descriptors"] if n else "")' <<<"$ES_BODY" 2>/dev/null)
    if [ "${fds:-0}" -ge 65535 ]; then pass "Max open files: $fds"; else fail "Max open files: ${fds:-?} (needs 65535)"; fi
  fi
  local log=/var/log/elasticsearch/$CLUSTER_NAME.log n
  if [ -r "$log" ]; then
    n=$(tail -n 500 "$log" | grep -c '\]\[ERROR\]' || true)
    if [ "$n" -eq 0 ]; then pass "No ERROR in the last 500 log lines"; else warn "$n ERROR line(s) in the last 500 lines of $log"; fi
  fi
}

# ---------------------------------------------------------------------------------------------
check_cluster() {
  step "Cluster $CLUSTER_NAME (asking $ES_BASE)"
  if ! es_req GET /_cluster/health; then fail "Cannot read cluster health (HTTP $ES_CODE): $ES_BODY"; return; fi
  local h=$ES_BODY status nodes unassigned cname
  status=$(json_get status <<<"$h")
  nodes=$(json_get number_of_nodes <<<"$h")
  unassigned=$(json_get unassigned_shards <<<"$h")
  cname=$(json_get cluster_name <<<"$h")
  if [ "$cname" = "$CLUSTER_NAME" ]; then pass "Cluster name: $cname"; else fail "Cluster name is '$cname', env.sh says $CLUSTER_NAME"; fi
  case $status in
    green) pass "Health: green" ;;
    yellow) warn "Health: yellow ($unassigned unassigned shards: GET _cluster/allocation/explain tells why)" ;;
    *) fail "Health: $status ($unassigned unassigned shards)" ;;
  esac
  if [ "$nodes" -eq "${#ES_IPS[@]}" ]; then pass "$nodes nodes"; else fail "$nodes nodes in the cluster, env.sh lists ${#ES_IPS[@]}"; fi

  es_req GET "/_cat/nodes?h=name,ip,version,node.role,master,heap.max,ram.max&s=name" || { fail "Cannot read _cat/nodes"; return; }
  local nodes_txt=$ES_BODY i line n ip v roles m heap ram masters
  for i in "${!ES_NAMES[@]}"; do
    line=$(awk -v n="${ES_NAMES[$i]}" '$1 == n' <<<"$nodes_txt")
    if [ -z "$line" ]; then fail "${ES_NAMES[$i]} is not in the cluster"; continue; fi
    read -r n ip v roles m heap ram <<<"$line"
    [ "$ip" = "${ES_IPS[$i]}" ] || warn "$n publishes $ip, env.sh says ${ES_IPS[$i]}"
    [ "$v" = "$ES_VERSION" ] || warn "$n runs $v, env.sh says $ES_VERSION (in the middle of an upgrade?)"
    [ "$roles" = cdfhilmrstw ] || warn "$n has roles '$roles', expected cdfhilmrstw (every role)"
    pass "$(printf '%-12s %-15s %-8s %-12s heap %-6s of %-6s RAM%s' "$n" "$ip" "$v" "$roles" "$heap" "$ram" "$([ "$m" = '*' ] && echo '  <- elected master')")"
  done
  while read -r n; do
    [ -n "$n" ] || continue
    printf '%s\n' "${ES_NAMES[@]}" | grep -qxF "$n" || warn "$n is in the cluster but not in env.sh"
  done < <(awk '{print $1}' <<<"$nodes_txt")
  masters=$(awk '$5 == "*"' <<<"$nodes_txt" | wc -l)
  if [ "$masters" -eq 1 ]; then pass "Exactly one elected master"; else fail "$masters elected masters"; fi

  if es_req GET "/_cat/allocation?h=node,disk.percent,disk.avail&s=node"; then
    while read -r n pct avail; do
      [ -z "$pct" ] || [ "$n" = UNASSIGNED ] && continue
      if [ "$pct" -ge 90 ]; then fail "$n disk ${pct}% used ($avail free): above the 90% high watermark, shards move away"
      elif [ "$pct" -ge 85 ]; then warn "$n disk ${pct}% used ($avail free): at 85% no new shards go to this node"
      else pass "$n disk ${pct}% used ($avail free)"; fi
    done <<<"$ES_BODY"
  fi

  if es_req GET "/_cluster/settings?flat_settings=true"; then
    local alloc
    alloc=$("$PY" -c 'import json, sys
d = json.load(sys.stdin); k = "cluster.routing.allocation.enable"
print(d.get("transient", {}).get(k) or d.get("persistent", {}).get(k) or "")' <<<"$ES_BODY")
    if [ -n "$alloc" ] && [ "$alloc" != all ]; then
      warn "Shard allocation is '$alloc' (left from an upgrade?). Re-enable: PUT _cluster/settings {\"persistent\":{\"cluster.routing.allocation.enable\":null}}"
    else
      pass "Shard allocation is enabled"
    fi
  fi

  if es_req GET /_license; then
    info "License: $(json_get license.type <<<"$ES_BODY") ($(json_get license.status <<<"$ES_BODY"))"
  fi

  step "TLS and certificates"
  tls_to_es "$ES_CA_FILE"
  local base_saved=$ES_BASE soonest
  for ip in "${ES_IPS[@]}"; do
    ES_BASE=https://$ip:9200
    es_req GET /_ssl/certificates || { warn "$ip: cannot read its certificates"; continue; }
    soonest=$("$PY" -c 'import json, sys, datetime
now = datetime.datetime.now(datetime.timezone.utc)
best = None
for c in json.load(sys.stdin):
    exp = datetime.datetime.strptime(c["expiry"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)
    days = (exp - now).days
    if best is None or days < best[0]:
        best = (days, c["path"], c.get("alias") or "-", c["expiry"][:10])
print("%d %s %s %s" % best if best else "")' <<<"$ES_BODY")
    [ -n "$soonest" ] || continue
    read -r days path alias date <<<"$soonest"
    if [ "$days" -lt 30 ]; then fail "$ip: certificate $path ($alias) expires in $days days ($date)"
    elif [ "$days" -lt 90 ]; then warn "$ip: certificate $path ($alias) expires in $days days ($date)"
    else pass "$ip: first certificate to expire is $path ($alias), in $days days ($date)"; fi
  done
  ES_BASE=$base_saved
}

# ---------------------------------------------------------------------------------------------
check_kibana() {
  step "Kibana on this VM: $NODE_NAME"
  service_checks kibana kibana "$KIBANA_VERSION"
  if port_listening 5601; then pass "Port 5601 listening"; else fail "Port 5601 not listening"; fi
  tls_to_es /etc/kibana/certs/http_ca.crt
  local out level kver code
  out=$(curl -sS --max-time 20 -K <(_curl_auth) http://127.0.0.1:5601/api/status 2>&1)
  level=$(json_get status.overall.level <<<"$out")
  kver=$(json_get version.number <<<"$out")
  case $level in
    available) pass "Kibana status: available (version $kver)" ;;
    degraded) warn "Kibana status: degraded: $(json_get status.overall.summary <<<"$out")" ;;
    '') fail "Kibana status API did not answer: ${out:0:200}" ;;
    *) fail "Kibana status: $level: $(json_get status.overall.summary <<<"$out")" ;;
  esac
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$KIBANA_PUBLIC_URL/login" 2>/dev/null)
  if [ "$code" = 200 ]; then pass "$KIBANA_PUBLIC_URL/login answers"
  else warn "$KIBANA_PUBLIC_URL/login answered '$code' from this VM (check the URL in env.sh, DNS, or the firewall)"; fi
}

# ---------------------------------------------------------------------------------------------
check_logstash() {
  step "Logstash on this VM: $NODE_NAME"
  service_checks logstash logstash "$LOGSTASH_VERSION"
  if port_listening "$LS_BEATS_PORT"; then pass "Beats port $LS_BEATS_PORT listening"; else fail "Beats port $LS_BEATS_PORT not listening"; fi
  local root lstatus pipes ks=/etc/logstash/logstash.keystore
  root=$(curl -s --max-time 10 http://127.0.0.1:9600/ 2>/dev/null)
  lstatus=$(json_get status <<<"$root")
  case $lstatus in
    green) pass "Logstash API: status green (version $(json_get version <<<"$root"))" ;;
    yellow) warn "Logstash API: status yellow: curl -s localhost:9600/_health_report?pretty" ;;
    '') fail "Logstash API on 127.0.0.1:9600 does not answer (still starting?)" ;;
    *) fail "Logstash API: status $lstatus: curl -s localhost:9600/_health_report?pretty" ;;
  esac
  pipes=$(curl -s --max-time 10 http://127.0.0.1:9600/_node/pipelines 2>/dev/null | json_get pipelines | "$PY" -c 'import json, sys
try: print(" ".join(sorted(json.load(sys.stdin))))
except ValueError: pass')
  if grep -qw main <<<"$pipes"; then pass "Pipelines running: $pipes"; else fail "Pipeline 'main' is not running (running: ${pipes:-none})"; fi
  if [ -f "$ks" ] && [ "$(stat -c '%U %a' "$ks")" = "logstash 600" ]; then pass "Keystore $ks: owner logstash, mode 600"
  else warn "Keystore $ks: $(stat -c '%U:%G %a' "$ks" 2>/dev/null || echo missing) (expected logstash, 600)"; fi
  tls_to_es /etc/logstash/certs/http_ca.crt

  step "End-to-end: a test event through Logstash into Elasticsearch"
  local tok resp
  tok="elkairgapcheck$(date +%s)$RANDOM"
  resp=$(curl -s --max-time 10 -H 'Content-Type: application/json' -d "{\"message\":\"$tok\"}" "http://127.0.0.1:$LS_TEST_PORT/" 2>&1)
  if [ "$resp" = ok ]; then pass "Test input on 127.0.0.1:$LS_TEST_PORT accepted the event"
  else fail "Test input on 127.0.0.1:$LS_TEST_PORT answered: ${resp:-nothing} (is the http input in the pipeline?)"; return; fi
  arrived() {
    es_req GET "/logs-logstash-default/_search?q=message:$tok&size=0&filter_path=hits.total.value" &&
      [ "$(json_get hits.total.value <<<"$ES_BODY")" -ge 1 ] 2>/dev/null
  }
  if wait_for 60 "the event in logs-logstash-default" arrived; then pass "The test event is in Elasticsearch (data stream logs-logstash-default)"
  else fail "The test event did not reach Elasticsearch: tail -n 50 /var/log/logstash/logstash-plain.log"; fi
}

# ---------------------------------------------------------------------------------------------
need_elastic_password
if [ "$MODE" = auto ]; then
  case $ROLE in
    es) check_es_local ;;
    kibana) check_kibana ;;
    logstash) check_logstash ;;
  esac
fi
check_cluster
summary
