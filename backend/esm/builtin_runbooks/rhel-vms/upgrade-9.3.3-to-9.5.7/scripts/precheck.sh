#!/usr/bin/env bash
# precheck.sh - read-only checks before the upgrade. Changes nothing. Run as root on EVERY server.
#
# Usage: ./precheck.sh [cluster]
#   ./precheck.sh            this server (what is installed, its new package, disk, settings) and,
#                            on the first node of ES_HOSTS, the whole cluster
#   ./precheck.sh cluster    only the cluster checks, from any server
#
# The cluster checks: health, versions, the upgrade order, disk, shards, snapshot, machine learning,
# deprecations, archived settings, and what changed in 9.4 and 9.5 that may touch your cluster.
# Exit code 0 = no FAIL. Go on with the upgrade only when every server says "0 failed".
set -uo pipefail
. "$(dirname "$0")/lib.sh"
load_env
MODE=${1:-auto}
case $MODE in
  auto | cluster) ;;
  -h | --help) sed -n '2,13p' "$0"; exit 0 ;;
  *) die "Unknown argument '$MODE'. Use: ./precheck.sh  or  ./precheck.sh cluster" ;;
esac
[ "$MODE" = auto ] && need_root

# ---------------------------------------------------------------------------------------------
check_server() {
  local products p have rel
  step "This server: $(hostname) ($(local_ips | grep -v '^127\.\|^::1$\|^fe80' | tr '\n' ' '))"
  rel=$(cat /etc/redhat-release 2>/dev/null)
  case $rel in
    *"release 9"*) pass "$rel" ;;
    *"release 8"* | *"release 10"*) warn "$rel: these steps were written for RHEL 9; check Elastic's support matrix for $TARGET_VERSION" ;;
    *) warn "Not RHEL (${rel:-no /etc/redhat-release}): the steps assume RHEL 9 and RPM packages" ;;
  esac
  products=$(installed_products)
  [ -n "$products" ] || { fail "Neither Elasticsearch, Kibana nor Logstash is installed (rpm -q)"; return; }
  for p in $products; do
    have=$(installed_version "$p")
    if [ "$have" = "$TARGET_VERSION" ]; then pass "$p is already $TARGET_VERSION"; continue; fi
    if ! ver_ge "$TARGET_VERSION" "$have"; then fail "$p $have is newer than $TARGET_VERSION: Elastic does not support downgrades"; continue; fi
    if [ "$(ver_major "$have")" != "$(ver_major "$TARGET_VERSION")" ]; then
      fail "$p $have -> $TARGET_VERSION is a MAJOR upgrade: this runbook is for 9.x -> 9.x only"; continue
    fi
    if [ -n "$FROM_VERSION" ] && [ "$have" != "$FROM_VERSION" ]; then warn "$p $have is installed, env.sh says FROM_VERSION=$FROM_VERSION"
    else pass "$p $have installed, upgrade to $TARGET_VERSION"; fi
    if systemctl is-active -q "$p"; then pass "$p is running"; else warn "$p is not running"; fi
    verify_package "$p"
  done
  local free
  free=$(gb_free /usr/share)
  if [ "${free:-0}" -ge 3 ]; then pass "/usr/share: ${free} GB free (the new package needs about 2 GB while it installs)"
  elif [ "${free:-0}" -ge 2 ]; then warn "/usr/share: only ${free} GB free"
  else fail "/usr/share: only ${free:-?} GB free; the RPM upgrade needs about 2 GB"; fi
  free=$(gb_free /var/log)
  [ "${free:-0}" -ge 1 ] && pass "/var/log: ${free} GB free" || warn "/var/log: ${free:-?} GB free"
  case " $products " in *" elasticsearch "*) check_es_server ;; esac
  case " $products " in *" kibana "*) check_kibana_server ;; esac
  case " $products " in *" logstash "*) check_logstash_server ;; esac
}

# rpm -V: a config file you edited (5 = content changed) keeps your copy; the new defaults go to .rpmnew
edited_config() { rpm -V "$1" 2>/dev/null | awk '$1 ~ /5/ && $2 == "c" {print $3}'; }

check_es_server() {
  local yml=/etc/elasticsearch/elasticsearch.yml me f plugins p missing=''
  step "Elasticsearch on this server"
  if me=$(es_local_host); then pass "This server is $me in ES_HOSTS"
  else fail "None of ES_HOSTS in env.sh is this server: add it ($(local_ips | grep -v '^127\.\|^::1$\|^fe80' | head -n1))"; fi
  if grep -qE '^[[:space:]]*cluster\.initial_master_nodes' "$yml"; then
    warn "cluster.initial_master_nodes is set in $yml: Elastic says to remove it from a cluster that has formed"
  else pass "cluster.initial_master_nodes is not set"; fi
  if grep -qE '^[[:space:]]*discovery\.(seed_hosts|seed_providers)' "$yml"; then pass "discovery.seed_hosts is set"
  else warn "Neither discovery.seed_hosts nor discovery.seed_providers is set in $yml"; fi
  for f in $(edited_config elasticsearch); do
    case $f in
      */jvm.options) warn "You edited $f: RPM keeps it and writes jvm.options.rpmnew. Elastic's advice: move your lines to /etc/elasticsearch/jvm.options.d/*.options" ;;
      */log4j2.properties) warn "You edited $f: after the upgrade compare it with log4j2.properties.rpmnew" ;;
      */elasticsearch.yml | */users* | */roles* | */role_mapping.yml) ;;
      *) info "Edited config file (kept by RPM): $f" ;;
    esac
  done
  grep -qE '^[[:space:]]*RESTART_ON_UPGRADE=true' /etc/sysconfig/elasticsearch 2>/dev/null &&
    warn "RESTART_ON_UPGRADE=true in /etc/sysconfig/elasticsearch: RPM would start the node by itself right after rpm -U. Set it to false"
  if grep -qE '^[[:space:]]*ES_JAVA_HOME=.+' /etc/sysconfig/elasticsearch 2>/dev/null; then
    warn "ES_JAVA_HOME is set in /etc/sysconfig/elasticsearch: $TARGET_VERSION is tested with its bundled JDK"
  else pass "Elasticsearch uses its bundled JDK"; fi
  plugins=$(/usr/share/elasticsearch/bin/elasticsearch-plugin list 2>/dev/null)
  if [ -z "$plugins" ]; then pass "No plugins"
  else
    for p in $plugins; do [ -f "$PLUGIN_DIR/$p-$TARGET_VERSION.zip" ] || missing+="$p "; done
    if [ -z "$missing" ]; then pass "Plugins $(words "$plugins") have their $TARGET_VERSION .zip in $PLUGIN_DIR"
    else fail "Plugins need their $TARGET_VERSION version as a .zip in $PLUGIN_DIR: ${missing% } (<name>-$TARGET_VERSION.zip)"; fi
  fi
  if /usr/share/elasticsearch/bin/elasticsearch-keystore has-passwd >/dev/null 2>&1; then
    info "The Elasticsearch keystore has a password: cluster-state-encryption.sh will ask for it"
  fi
}

check_kibana_server() {
  local yml=/etc/kibana/kibana.yml plugins ram
  step "Kibana on this server"
  [ -f "$yml" ] && pass "$yml is here" || fail "$yml not found"
  plugins=$(find /usr/share/kibana/plugins -mindepth 1 -maxdepth 1 -type d -printf '%f ' 2>/dev/null)
  if [ -z "$plugins" ]; then pass "No Kibana plugins"
  else fail "Kibana plugins must match the Kibana version exactly. Put their $TARGET_VERSION .zip files in $PLUGIN_DIR: $(words "$plugins")"; fi
  ram=$(ram_gb)
  if [ "$ram" -ge 2 ]; then pass "RAM: $ram GB (for 9.x Elastic recommends at least 2 GB per Kibana with a Platinum or Enterprise license)"
  else warn "RAM: $ram GB; for 9.x Elastic recommends at least 2 GB per Kibana with a Platinum or Enterprise license"; fi
  if grep -qE '^[[:space:]]*xpack\.actions\.proxyUrl' "$yml" 2>/dev/null; then
    warn "Kibana's connectors use a proxy (xpack.actions.proxyUrl): from 9.5.2 the email connector checks an HTTPS proxy's certificate. If it is self-signed or untrusted, trust it or set xpack.actions.ssl.proxyVerificationMode: none"
  fi
  if [ "$KIBANA_KEEP_ENGLISH" = yes ]; then info "9.5 shows Kibana in the browser's language: upgrade-kibana.sh keeps it in English (KIBANA_KEEP_ENGLISH=yes)"
  else info "9.5 shows Kibana in the browser's language (German, French, Japanese, Chinese when the browser asks for them)"; fi
}

# The pipeline files Logstash runs: from pipelines.yml, else conf.d
ls_pipeline_files() {
  local p
  p=$(grep -E '^[[:space:]-]*path\.config[[:space:]]*:' /etc/logstash/pipelines.yml 2>/dev/null | sed -E "s/^[^:]+:[[:space:]]*//; s/^[\"']//; s/[\"'][[:space:]]*$//")
  [ -n "$p" ] || p='/etc/logstash/conf.d/*.conf'
  # shellcheck disable=SC2086   # the globs in path.config are meant to expand
  ls -1 $p 2>/dev/null
}

check_logstash_server() {
  local files f java new_gemfile custom=''
  step "Logstash on this server"
  files=$(ls_pipeline_files)
  if [ -z "$files" ]; then warn "No pipeline files found (pipelines.yml or /etc/logstash/conf.d)"
  else pass "Pipeline files: $(words "$files")"; fi
  for f in $files; do
    if grep -qE 'partitioner[[:space:]]*=>[[:space:]]*"?(default|uniform_sticky)' "$f"; then
      fail "$f: a kafka output with partitioner default/uniform_sticky fails to start in 9.5. Remove the partitioner line"
    fi
    if grep -qE '^[^#]*\bpipe[[:space:]]*\{' "$f"; then
      fail "$f uses the pipe plugin, which 9.5 no longer ships. Put the offline pack with it in $PLUGIN_DIR (see the runbook)"
    fi
    grep -q 'elastic_integration' "$f" && info "$f uses the elastic_integration filter: upgrade Logstash right after Elasticsearch, before Kibana"
  done
  java=$(grep -hE '^[[:space:]]*(export[[:space:]]+)?(LS_JAVA_HOME|JAVA_HOME)=.+' /etc/sysconfig/logstash /etc/default/logstash /etc/logstash/startup.options 2>/dev/null | head -n1)
  if [ -n "$java" ]; then warn "Logstash uses its own Java ($java): 9.4 and later need Java 21 or later. The bundled JDK is safest"
  else pass "Logstash uses its bundled JDK"; fi
  # Plugins you added are lost when the package replaces /usr/share/logstash: compare with the new package
  if command -v rpm2cpio >/dev/null && command -v cpio >/dev/null && [ -f "$(pkg_file logstash)" ]; then
    new_gemfile=$(rpm2cpio "$(pkg_file logstash)" 2>/dev/null | cpio -i --quiet --to-stdout ./usr/share/logstash/Gemfile 2>/dev/null)
    if [ -n "$new_gemfile" ]; then
      while IFS= read -r f; do
        grep -q "\"$f\"" <<<"$new_gemfile" || custom+="$f "
      done < <(grep -oE '^gem "logstash-(input|output|filter|codec|integration)-[^"]+"' /usr/share/logstash/Gemfile | cut -d'"' -f2)
      if [ -z "$custom" ]; then pass "Every installed Logstash plugin ships with $TARGET_VERSION"
      elif compgen -G "$PLUGIN_DIR/logstash-offline-plugins-*.zip" >/dev/null; then
        pass "Plugins not in $TARGET_VERSION (${custom% }) come from the offline pack in $PLUGIN_DIR"
      else fail "These plugins are not in the $TARGET_VERSION package and would be lost: ${custom% }. Make an offline pack (runbook) and put it in $PLUGIN_DIR"; fi
    fi
  else
    info "rpm2cpio/cpio or the package is missing: plugins not compared with $TARGET_VERSION"
  fi
  if [ "$(yml_value /etc/logstash/logstash.yml queue.type)" = persisted ]; then
    info "Persistent queue on: events waiting in it stay on disk through the upgrade"
  fi
}

# ---------------------------------------------------------------------------------------------
check_cluster() {
  local status nodes versions n wait_names
  step "The cluster (through $ES_BASE)"
  es_req GET /_cluster/health || { fail "Cannot read the cluster health (HTTP $ES_CODE)"; return; }
  status=$(json_get status <<<"$ES_BODY")
  nodes=$(json_get number_of_nodes <<<"$ES_BODY")
  case $status in
    green) pass "Health: green" ;;
    *) fail "Health: $status. Start a rolling upgrade from green only: GET _cluster/allocation/explain says why" ;;
  esac
  [ "$(json_get unassigned_shards <<<"$ES_BODY")" = 0 ] || warn "$(json_get unassigned_shards <<<"$ES_BODY") unassigned shards"
  [ "$(json_get number_of_pending_tasks <<<"$ES_BODY")" = 0 ] || warn "$(json_get number_of_pending_tasks <<<"$ES_BODY") pending cluster tasks"
  if [ "$nodes" = "${#ES_HOSTS[@]}" ]; then pass "$nodes nodes, as in ES_HOSTS"
  else warn "The cluster has $nodes nodes, ES_HOSTS lists ${#ES_HOSTS[@]}: list every node in env.sh"; fi

  es_plan || { fail "Cannot read the nodes (HTTP $ES_CODE)"; return; }
  versions=$(es_versions)
  n=$(wc -l <<<"$versions")
  if [ "$n" -eq 1 ]; then pass "Every node runs $versions"
  else warn "Mixed versions ($(words "$versions")): an upgrade is half-way. ./plan.sh shows what is left"; fi
  for v in $versions; do
    ver_ge "$TARGET_VERSION" "$v" || fail "A node runs $v, newer than $TARGET_VERSION"
  done
  info "Upgrade order (plan.sh shows it any time):"
  print_plan
  wait_names=$(awk -F'\t' '$2 == "master-eligible" && $8 == "no"' <<<"$PLAN" | wc -l)
  [ "$wait_names" -gt 0 ] && info "$wait_names dedicated master node(s): they go last, the elected one at the very end"

  es_req GET '/_cluster/settings?include_defaults=false&flat_settings=true'
  local alloc archived
  alloc=$(py 'print((d or {}).get("persistent", {}).get("cluster.routing.allocation.enable") or (d or {}).get("transient", {}).get("cluster.routing.allocation.enable") or "")' <<<"$ES_BODY")
  if [ -z "$alloc" ] || [ "$alloc" = all ]; then pass "Shard allocation: all"
  else warn "cluster.routing.allocation.enable is '$alloc' (a stopped upgrade?). The upgrade scripts set it back"; fi
  if py 'sys.exit(0 if (d or {}).get("transient") else 1)' <<<"$ES_BODY"; then
    warn "Transient cluster settings exist: they are lost when the master restarts. Make them persistent first"
  fi
  archived=$(py 'print(" ".join(k for s in ("persistent", "transient") for k in (d or {}).get(s, {}) if k.startswith("archived.")))' <<<"$ES_BODY")
  if [ -n "$archived" ]; then warn "Archived cluster settings: $archived. Remove: PUT _cluster/settings {\"persistent\":{\"archived.*\":null}}"
  else pass "No archived cluster settings"; fi
  if es_req GET '/*/_settings?flat_settings=true&filter_path=**.settings.archived*'; then
    archived=$(py 'print(" ".join(sorted((d or {}).keys())))' <<<"$ES_BODY")
    if [ -n "$archived" ]; then warn "Indices with archived settings: $archived. Remove: PUT <index>/_settings {\"archived.*\":null}"
    else pass "No archived index settings"; fi
  fi

  # Disk and shards
  if es_req GET '/_cat/allocation?format=json&bytes=gb&h=node,disk.percent,disk.avail,shards'; then
    while IFS=$'\t' read -r lvl msg; do
      case $lvl in PASS) pass "$msg" ;; WARN) warn "$msg (low watermark 85%: replicas may not come back after a restart)" ;; *) fail "$msg (high watermark 90%)" ;; esac
    done < <(py '
for n in d or []:
    if n.get("node") == "UNASSIGNED":
        continue
    p = int(n.get("disk.percent") or 0)
    print(("FAIL" if p >= 90 else "WARN" if p >= 85 else "PASS") + "\t" + "%s: disk %s%% used, %s GB free, %s shards" % (n["node"], p, n.get("disk.avail"), n.get("shards")))
' <<<"$ES_BODY")
  fi

  check_snapshot_age
  check_ml
  check_changes_94_95
  check_deprecations
  check_kibana_space
  if es_req GET /_license; then
    local type exp
    type=$(json_get license.type <<<"$ES_BODY")
    exp=$(json_get license.expiry_date <<<"$ES_BODY")
    info "License: $type${exp:+, until $exp}"
  fi
  if es_req GET /_remote/info && [ "$ES_BODY" != '{}' ]; then
    warn "Remote clusters are configured: upgrade them first (or keep them on a compatible version). In 9.5 a search exclusion (-index) only affects the targets listed before it"
  fi
}

check_snapshot_age() {
  [ -n "$SNAPSHOT_REPO" ] || { warn "SNAPSHOT_REPO is empty in env.sh: no backup before the upgrade (Elasticsearch cannot be downgraded)"; return; }
  if ! es_req GET "/_snapshot/$SNAPSHOT_REPO"; then
    warn "Snapshot repository '$SNAPSHOT_REPO' does not exist yet: ./snapshot.sh registers it (needs SNAPSHOT_DIR in path.repo)"
    return
  fi
  es_req GET "/_snapshot/$SNAPSHOT_REPO/_all?sort=start_time&order=desc&size=1&verbose=false" || return
  local age
  age=$(py '
import time
s = [x for x in (d or {}).get("snapshots", []) if x.get("state") == "SUCCESS"]
print("" if not s else int((time.time() * 1000 - s[0].get("start_time_in_millis", 0)) / 3600000))
' <<<"$ES_BODY")
  if [ -z "$age" ]; then warn "No successful snapshot in '$SNAPSHOT_REPO' yet: run ./snapshot.sh before the upgrade"
  elif [ "$age" -le 24 ]; then pass "Last successful snapshot in '$SNAPSHOT_REPO': ${age} h ago"
  else warn "Last successful snapshot in '$SNAPSHOT_REPO' is ${age} h old: run ./snapshot.sh just before the upgrade"; fi
}

check_ml() {
  local jobs feeds models
  es_req GET '/_ml/anomaly_detectors?allow_no_match=true&filter_path=count' && jobs=$(json_get count <<<"$ES_BODY")
  es_req GET '/_ml/datafeeds?allow_no_match=true&filter_path=count' && feeds=$(json_get count <<<"$ES_BODY")
  if [ "${jobs:-0}" -gt 0 ] || [ "${feeds:-0}" -gt 0 ]; then
    info "Machine learning: ${jobs:-0} anomaly jobs, ${feeds:-0} datafeeds. upgrade-es-node.sh pauses them (ML upgrade mode), finish-es.sh resumes them"
  else pass "No anomaly detection jobs or datafeeds"; fi
  if es_req GET '/_ml/trained_models/_stats?allow_no_match=true&filter_path=trained_model_stats.model_id,trained_model_stats.deployment_stats.state'; then
    models=$(py 'print(" ".join("%s (%s)" % (m["model_id"], m["deployment_stats"]["state"]) for m in (d or {}).get("trained_model_stats", []) if "deployment_stats" in m))' <<<"$ES_BODY")
    [ -n "$models" ] && info "Model deployments: $models. They move to another node while a node restarts; postcheck.sh checks them"
  fi
}

# What changed in 9.4 and 9.5 (Elastic's breaking changes) that your cluster may use
check_changes_94_95() {
  local found
  if es_req GET '/_ilm/policy?filter_path=*.policy.phases.*.actions'; then
    found=$(py '
out = []
for name, p in (d or {}).items():
    for phase, ph in p.get("policy", {}).get("phases", {}).items():
        ds = ph.get("actions", {}).get("downsample")
        if ds is not None and "force_merge_index" not in ds:
            out.append("%s/%s" % (name, phase))
print(" ".join(out))
' <<<"$ES_BODY")
    [ -n "$found" ] && warn "9.4: ILM downsample no longer force-merges by default. Policies with downsample: $found (add \"force_merge_index\": true if you need it)"
    found=$(py '
out = []
for name, p in (d or {}).items():
    for phase, ph in p.get("policy", {}).get("phases", {}).items():
        al = ph.get("actions", {}).get("allocate") or {}
        if "number_of_replicas" in al:
            out.append("%s/%s" % (name, phase))
print(" ".join(out))
' <<<"$ES_BODY")
    [ -n "$found" ] && info "9.4.5/9.5.1: an ILM allocate action with number_of_replicas now removes auto_expand_replicas: $found"
  fi
  if es_req GET '/_data_stream?filter_path=data_streams.name,data_streams.index_mode'; then
    found=$(py 'print(" ".join(x["name"] for x in (d or {}).get("data_streams", []) if x.get("index_mode") == "time_series"))' <<<"$ES_BODY")
    [ -n "$found" ] && warn "Time series data streams ($found): 9.5 rejects documents more than 9 minutes in the future (was 30; index.look_ahead_time brings it back) and 9.4 turned off their sequence numbers (if_seq_no)"
  fi
}

check_deprecations() {
  local counts
  es_req GET /_migration/deprecations || return
  counts=$(py '
c = {"critical": 0, "warning": 0}
def walk(x):
    if isinstance(x, dict):
        if "level" in x and "message" in x:
            c[x["level"]] = c.get(x["level"], 0) + 1
        for v in x.values():
            walk(v)
    elif isinstance(x, list):
        for v in x:
            walk(v)
walk(d)
print(c["critical"], c["warning"])
' <<<"$ES_BODY")
  read -r crit wrn <<<"$counts"
  if [ "${crit:-0}" -gt 0 ]; then
    info "Deprecation API: $crit critical, $wrn warnings. They are about the NEXT major version (10.x), not this upgrade: Kibana -> Upgrade Assistant lists them"
  else pass "Deprecation API: no critical issues ($wrn warnings)"; fi
}

# Kibana migrates its saved objects at the first start: Elastic asks for twice the size of .kibana free
check_kibana_space() {
  local need avail
  es_req GET '/_cat/indices/.kibana*?format=json&bytes=b&h=store.size&expand_wildcards=all' || return
  need=$(py 'print(2 * sum(int(x.get("store.size") or 0) for x in d or []) // 1048576)' <<<"$ES_BODY")
  es_req GET '/_cat/allocation?format=json&bytes=b&h=node,disk.avail' || return
  avail=$(py 'v = [int(x["disk.avail"]) for x in d or [] if x.get("node") != "UNASSIGNED" and x.get("disk.avail")]; print(min(v) // 1048576 if v else 0)' <<<"$ES_BODY")
  if [ "${avail:-0}" -gt "${need:-0}" ]; then pass "Space for Kibana's migration: needs ${need} MB, every node has ${avail}+ MB free"
  else warn "Kibana's migration needs ${need} MB free; a node has only ${avail} MB"; fi
}

# ---------------------------------------------------------------------------------------------
first_es=$(es_local_host || true)
if [ "$MODE" = auto ]; then
  check_server
  case " $(installed_products) " in
    *" elasticsearch "* | *" kibana "* | *" logstash "*) need_password ;;
  esac
  step "Elasticsearch from this server"
  if es_req GET /; then pass "Elasticsearch answers at $ES_BASE (CA $ES_CA_FILE): $(json_get version.number <<<"$ES_BODY")"
  else fail "Elasticsearch does not answer at $ES_BASE"; fi
  if [ -n "$first_es" ] && [ "$first_es" = "${ES_HOSTS[0]}" ]; then
    check_cluster
  else
    info "The cluster checks run on ${ES_HOSTS[0]} (the first of ES_HOSTS), or here with: ./precheck.sh cluster"
  fi
else
  need_password
  check_cluster
fi
summary
