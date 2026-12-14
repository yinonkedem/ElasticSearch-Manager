#!/usr/bin/env bash
# lib.sh - helpers shared by the upgrade scripts. It is sourced by them, never run on its own.
# shellcheck disable=SC2034   # many variables set here are read by the scripts that source this file

LIB_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
BUNDLE_DIR=$(cd "$LIB_DIR/.." && pwd)

# ---------------------------------------------------------------------------------------------
# Output: [PASS] [WARN] [FAIL] lines, counted; summary returns non-zero if anything failed
# ---------------------------------------------------------------------------------------------
if [ -t 1 ]; then
  C_G=$'\e[32m' C_Y=$'\e[33m' C_R=$'\e[31m' C_B=$'\e[1m' C_0=$'\e[0m'
else
  C_G='' C_Y='' C_R='' C_B='' C_0=''
fi
N_PASS=0 N_WARN=0 N_FAIL=0

pass() { N_PASS=$((N_PASS + 1)); printf '  %s[PASS]%s %s\n' "$C_G" "$C_0" "$*"; }
warn() { N_WARN=$((N_WARN + 1)); printf '  %s[WARN]%s %s\n' "$C_Y" "$C_0" "$*"; }
fail() { N_FAIL=$((N_FAIL + 1)); printf '  %s[FAIL]%s %s\n' "$C_R" "$C_0" "$*"; }
info() { printf '  [INFO] %s\n' "$*"; }
step() { printf '\n%s== %s%s\n' "$C_B" "$*" "$C_0"; }
die()  { printf '\n%s[ERROR]%s %s\n' "$C_R" "$C_0" "$*" >&2; exit 1; }
indent() { sed 's/^/      /'; }
words() { tr -s ' \n\t' '   ' <<<"$1" | sed 's/^ //; s/ $//'; }   # a list on one line

summary() {
  local color=$C_G
  [ "$N_WARN" -gt 0 ] && color=$C_Y
  [ "$N_FAIL" -gt 0 ] && color=$C_R
  printf '\n%sResult: %d passed, %d warnings, %d failed%s\n' "$color" "$N_PASS" "$N_WARN" "$N_FAIL" "$C_0"
  [ "$N_FAIL" -eq 0 ]
}

need_root() { [ "$(id -u)" -eq 0 ] || die "Run this as root (sudo -i first)."; }

# Stop on the first failed check: for steps that must not continue on a FAIL
stop_if_failed() { [ "$N_FAIL" -eq 0 ] || die "$N_FAIL check(s) failed above. Fix them, then run this script again."; }

# Ask y/N; returns 0 for yes. Reads the terminal even when stdin is redirected. ASSUME_YES=yes answers yes.
confirm() {
  local answer
  [ "${ASSUME_YES:-no}" = yes ] && { echo "$1 [y/N] y (--yes)"; return 0; }
  read -r -p "$1 [y/N] " answer </dev/tty || return 1
  [[ $answer =~ ^[Yy]([Ee][Ss])?$ ]]
}

# ---------------------------------------------------------------------------------------------
# env.sh
# ---------------------------------------------------------------------------------------------
load_env() {
  ENV_FILE=${UPGRADE_ENV:-$LIB_DIR/env.sh}
  [ -f "$ENV_FILE" ] || die "$ENV_FILE not found. Run: cp $LIB_DIR/env.example.sh $LIB_DIR/env.sh, then put in your values."
  # shellcheck source=env.example.sh
  . "$ENV_FILE"

  : "${TARGET_VERSION:?TARGET_VERSION is not set in env.sh}"
  FROM_VERSION=${FROM_VERSION:-}
  declare -p ES_HOSTS >/dev/null 2>&1 || ES_HOSTS=()
  declare -p KIBANA_HOSTS >/dev/null 2>&1 || KIBANA_HOSTS=()
  declare -p LOGSTASH_HOSTS >/dev/null 2>&1 || LOGSTASH_HOSTS=()
  [ "${#ES_HOSTS[@]}" -ge 1 ] || die "ES_HOSTS is empty in env.sh: list every Elasticsearch node."
  ES_PORT=${ES_PORT:-9200}
  ES_USER=${ES_USER:-elastic}
  ES_CA=${ES_CA:-}
  KIBANA_PORT=${KIBANA_PORT:-5601}
  KIBANA_KEEP_ENGLISH=${KIBANA_KEEP_ENGLISH:-yes}
  SNAPSHOT_REPO=${SNAPSHOT_REPO:-}
  SNAPSHOT_DIR=${SNAPSHOT_DIR:-}

  PKG_DIR=${PKG_DIR:-$BUNDLE_DIR/packages}
  PLUGIN_DIR=$PKG_DIR/plugins
  LOG_DIR=/var/log/elk-upgrade
  [[ $TARGET_VERSION =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "TARGET_VERSION=$TARGET_VERSION in env.sh is not a version like 9.5.7"
}

# ---------------------------------------------------------------------------------------------
# This server
# ---------------------------------------------------------------------------------------------
# Every IP address of this server, one per line. UPGRADE_LOCAL_IP overrides it (tests only).
local_ips() {
  if [ -n "${UPGRADE_LOCAL_IP:-}" ]; then echo "$UPGRADE_LOCAL_IP"; return; fi
  ip -o addr show 2>/dev/null | awk '{split($4, a, "/"); print a[1]}'
}

# True if HOST (an IP or a name from env.sh) is this server
is_local_host() {
  local h=$1 ips addr
  ips=$(local_ips)
  grep -qxiF "$h" <<<"$ips" && return 0
  if [ -z "${UPGRADE_LOCAL_IP:-}" ]; then
    for addr in "$(hostname 2>/dev/null)" "$(hostname -s 2>/dev/null)" "$(hostname -f 2>/dev/null)"; do
      [ -n "$addr" ] && [ "${h,,}" = "${addr,,}" ] && return 0
    done
  fi
  for addr in $(getent ahosts "$h" 2>/dev/null | awk '{print $1}' | sort -u); do
    case $addr in 127.* | ::1) continue ;; esac
    grep -qxF "$addr" <<<"$ips" && return 0
  done
  return 1
}

# The entry of ES_HOSTS that is this server, or nothing
es_local_host() {
  local h
  for h in "${ES_HOSTS[@]}"; do
    is_local_host "$h" && { echo "$h"; return 0; }
  done
  return 1
}

# Installed version of an RPM, empty if not installed
installed_version() { rpm -q --qf '%{VERSION}' "$1" 2>/dev/null | grep -E '^[0-9]' || true; }

# The products installed here: elasticsearch kibana logstash (space separated)
installed_products() {
  local p out=''
  for p in elasticsearch kibana logstash; do
    [ -n "$(installed_version "$p")" ] && out+="$p "
  done
  echo "${out% }"
}

# ---------------------------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------------------------
PY=$(command -v python3 2>/dev/null || { [ -x /usr/libexec/platform-python ] && echo /usr/libexec/platform-python; } || true)

# json_get a.b.0.c  < json   -> prints the value ("" if missing); lists/objects print as JSON
json_get() {
  [ -n "$PY" ] || die "python3 (or /usr/libexec/platform-python) is needed to read JSON"
  "$PY" -c '
import json, sys
try:
    d = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
for k in sys.argv[1].split(".") if sys.argv[1] else []:
    if isinstance(d, list):
        d = d[int(k)] if k.isdigit() and int(k) < len(d) else None
    elif isinstance(d, dict):
        d = d.get(k)
    else:
        d = None
    if d is None:
        break
if d is None:
    print("")
elif isinstance(d, (dict, list)):
    print(json.dumps(d))
elif isinstance(d, bool):
    print("true" if d else "false")
else:
    print(d)
' "$1"
}

# py CODE [ARGS...] < json: run a small Python program on a JSON document (in variable d; args in a)
py() {
  local code=$1
  shift
  [ -n "$PY" ] || die "python3 (or /usr/libexec/platform-python) is needed to read JSON"
  "$PY" -c "
import json, sys
a = sys.argv[1:]
try:
    d = json.load(sys.stdin)
except ValueError:
    d = None
$code" "$@"
}

# ver_ge A B: true if version A >= version B.  ver_major 9.5.7 -> 9
ver_ge() { [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -n1)" = "$2" ]; }
ver_major() { echo "${1%%.*}"; }

# A random secret of letters and digits
random_secret() { local s; s=$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom 2>/dev/null | head -c "${1:-32}"); printf '%s' "$s"; }

# wait_for SECONDS DESCRIPTION COMMAND...: retry COMMAND every 5 s until it succeeds or time runs out
wait_for() {
  local limit=$1 what=$2 start=$SECONDS
  shift 2
  printf '  waiting for %s ' "$what"
  until "$@" >/dev/null 2>&1; do
    if [ $((SECONDS - start)) -ge "$limit" ]; then printf ' gave up after %ss\n' "$limit"; return 1; fi
    printf '.'
    sleep "${WAIT_STEP:-5}"
  done
  printf ' ok (%ss)\n' "$((SECONDS - start))"
}

gb_free() { df -P -BG "$1" 2>/dev/null | awk 'NR==2 {gsub("G", "", $4); print $4}'; }
ram_gb()  { awk '/^MemTotal:/ {printf "%d", ($2 / 1048576) + 0.5}' /proc/meminfo; }

# Is a TCP port listening on this server?
port_listening() { ss -Hltn "sport = :$1" 2>/dev/null | grep -q .; }

# tcp_open HOST PORT: something answers on HOST:PORT
tcp_open() { timeout "${3:-3}" bash -c 'exec 3<>"/dev/tcp/$0/$1"' "$1" "$2" 2>/dev/null; }

url_host() { case $1 in *:*) echo "[$1]" ;; *) echo "$1" ;; esac; }   # IPv6 in brackets

# The active (not commented) value of KEY in a YAML settings file, quotes removed
yml_value() {
  grep -E "^[[:space:]]*${2//./\\.}[[:space:]]*:" "$1" 2>/dev/null | tail -n1 |
    sed -E "s/^[^:]+:[[:space:]]*//; s/[[:space:]]+#.*$//; s/^[\"']//; s/[\"']$//"
}

# Keep one copy of a file as it was before this run touched it
backup_once() {
  local f=$1 var
  var="BACKED_UP_$(echo "$f" | tr -c 'A-Za-z0-9' '_')"
  [ -n "${!var:-}" ] && return 0
  cp -p "$f" "$f.bak-elk-upgrade-$(date +%Y%m%d-%H%M%S)"
  printf -v "$var" 1
}

# ---------------------------------------------------------------------------------------------
# Packages: checksum, signing key, signature
# ---------------------------------------------------------------------------------------------
ELASTIC_GPG_FPR=46095ACC8548582C1A2699A9D27D666CD88E42B4   # from Elastic's install docs

pkg_file() { echo "$PKG_DIR/$1-${2:-$TARGET_VERSION}-x86_64.rpm"; }

# check_package NAME: file present and SHA-512 matches Elastic's .sha512 file
check_package() {
  local f b
  f=$(pkg_file "$1")
  b=$(basename "$f")
  if [ ! -f "$f" ]; then fail "$b is not in $PKG_DIR (upload it, then run setup-bundle.sh)"; return 1; fi
  if [ ! -f "$f.sha512" ]; then fail "$b.sha512 is not in $PKG_DIR (download it with the package)"; return 1; fi
  if (cd "$PKG_DIR" && sha512sum -c --status "$b.sha512" 2>/dev/null); then
    pass "$b: SHA-512 matches"
  else
    fail "$b: SHA-512 does NOT match $b.sha512 (damaged or incomplete copy: upload it again)"
    return 1
  fi
}

# The signing key is optional: without it the RPM signature is not checked, the SHA-512 checksum still is
check_gpg_key_file() {
  local k=$PKG_DIR/GPG-KEY-elasticsearch fpr home
  if [ ! -f "$k" ]; then
    info "GPG-KEY-elasticsearch is not in $PKG_DIR (optional): the SHA-512 checksum protects the package"
    return 0
  fi
  command -v gpg >/dev/null || { warn "gpg is not installed: cannot read the key's fingerprint"; return 0; }
  home=$(mktemp -d)
  fpr=$(GNUPGHOME=$home gpg --batch --with-colons --show-keys "$k" 2>/dev/null | awk -F: '$1 == "fpr" {print $10; exit}')
  rm -rf "$home"
  if [ "$fpr" = "$ELASTIC_GPG_FPR" ]; then pass "GPG-KEY-elasticsearch has Elastic's fingerprint"
  elif [ -z "$fpr" ]; then warn "Could not read the fingerprint of GPG-KEY-elasticsearch"
  else fail "GPG-KEY-elasticsearch has fingerprint $fpr, not Elastic's $ELASTIC_GPG_FPR"; return 1; fi
}

# rpm's own digest and signature check (the signature only if Elastic's key is in the RPM database;
# RHEL 9 refuses to import it because it is SHA-1 signed, which is fine: the SHA-512 check stays)
check_signature() {
  local f out
  f=$(pkg_file "$1")
  if ! rpm -q gpg-pubkey-d88e42b4 >/dev/null 2>&1 && [ -f "$PKG_DIR/GPG-KEY-elasticsearch" ]; then
    rpm --import "$PKG_DIR/GPG-KEY-elasticsearch" 2>/dev/null || true
  fi
  out=$(rpm -K "$f" 2>&1)
  if grep -q 'digests signatures OK' <<<"$out"; then pass "$(basename "$f"): RPM signature OK"
  elif grep -qi 'digests SIGNATURES NOT OK\|NOKEY' <<<"$out"; then info "$(basename "$f"): signature not checked (Elastic's key is not imported); digests OK"
  else fail "$(basename "$f"): rpm -K says: $out"; return 1; fi
}

verify_package() { check_package "$1" && check_gpg_key_file && check_signature "$1"; }

# rpm_upgrade NAME: rpm -U the target package, output kept in LOG_DIR. Lists the config files RPM
# kept (your changes) next to the new defaults it wrote as .rpmnew.
rpm_upgrade() {
  local name=$1 log marker new
  mkdir -p "$LOG_DIR"
  log=$LOG_DIR/rpm-$name-$TARGET_VERSION-$(date +%Y%m%d-%H%M%S).log
  marker=$LOG_DIR/.before-rpm-$name
  touch "$marker"
  if ! rpm -Uvh "$(pkg_file "$name")" >"$log" 2>&1; then
    tail -n 15 "$log" | indent
    die "rpm -U $name failed (full output: $log). The service is stopped: fix the cause, then run this script again."
  fi
  pass "$name upgraded to $(installed_version "$name") (output: $log)"
  systemctl daemon-reload
  new=$(find "/etc/$name" /etc/sysconfig /etc/default -maxdepth 3 \( -name '*.rpmnew' -o -name '*.rpmsave' \) -newer "$marker" 2>/dev/null)
  if [ -n "$new" ]; then
    warn "RPM kept your edited config files and wrote its new defaults beside them. Compare when you have time:"
    indent <<<"$new"
  fi
}

# ---------------------------------------------------------------------------------------------
# Elasticsearch REST calls
# ---------------------------------------------------------------------------------------------
# The CA that signed the Elasticsearch HTTP certificates
es_ca_file() {
  local f kyml=/etc/kibana/kibana.yml
  if [ -n "$ES_CA" ]; then echo "$ES_CA"; return; fi
  for f in /opt/elk-airgap/certs/ca-bundle.crt /etc/elasticsearch/certs/http_ca.crt /opt/elk-airgap/certs/http_ca.crt \
    "$(yml_value "$kyml" elasticsearch.ssl.certificateAuthorities | tr -d '[]' | cut -d, -f1 | tr -d ' ')" \
    /etc/kibana/certs/http_ca.crt /etc/logstash/certs/http_ca.crt "$BUNDLE_DIR/certs/http_ca.crt"; do
    [ -n "$f" ] && [ -r "$f" ] && { echo "$f"; return; }
  done
  echo /etc/elasticsearch/certs/http_ca.crt
}

es_url() { echo "https://$(url_host "$1"):$ES_PORT"; }

# es_pick [--not-local]: ES_BASE = this node when it answers (unless --not-local), else the first node that answers
es_pick() {
  local h me='' found=''
  me=$(es_local_host || true)
  if [ "${1:-}" != --not-local ] && [ -n "$me" ] && tcp_open "$me" "$ES_PORT"; then
    found=$me
  else
    for h in "${ES_HOSTS[@]}"; do
      [ "${1:-}" = --not-local ] && [ "$h" = "$me" ] && [ "${#ES_HOSTS[@]}" -gt 1 ] && continue
      if tcp_open "$h" "$ES_PORT"; then found=$h; break; fi
    done
  fi
  ES_BASE=$(es_url "${found:-${ES_HOSTS[0]}}")
}

es_init() {
  ES_CA_FILE=${ES_CA_FILE:-$(es_ca_file)}
  [ -n "${ES_BASE:-}" ] || es_pick "$@"
  [ -r "$ES_CA_FILE" ] || die "CA file $ES_CA_FILE not found. Set ES_CA in env.sh to the CA of port $ES_PORT."
}

# curl config with the user, fed through a pipe so the password never shows in 'ps'
_curl_auth() {
  local p=${ELASTIC_PASSWORD//\\/\\\\}
  p=${p//\"/\\\"}
  printf 'user = "%s:%s"\n' "$ES_USER" "$p"
}

# es_req METHOD PATH [extra curl args]  -> ES_CODE (HTTP status) and ES_BODY; returns 0 on 2xx
#   JSON body:  es_req PUT /x -H 'Content-Type: application/json' -d '{...}'
#   ES_TO=https://other:9200 es_req ...   calls another node
es_req() {
  local method=$1 path=$2 out base=${ES_TO:-$ES_BASE}
  shift 2
  out=$(curl -sS --max-time "${ES_TIMEOUT:-60}" -K <(_curl_auth) --cacert "$ES_CA_FILE" -X "$method" \
    -w '\n%{http_code}' "$base$path" "$@" 2>&1)
  ES_CODE=${out##*$'\n'}
  ES_BODY=${out%$'\n'*}
  ES_BODY=${ES_BODY%$'\n'}
  [[ $ES_CODE =~ ^[0-9]{3}$ ]] || { ES_BODY=$out; ES_CODE=000; }
  [[ $ES_CODE == 2* ]]
}
es_json() { es_req "$1" "$2" -H 'Content-Type: application/json' -d "$3"; }

# Ask for the password (unless ELASTIC_PASSWORD is already set) and prove it works
need_password() {
  es_init "$@"
  local tries=0
  while :; do
    if [ -z "${ELASTIC_PASSWORD:-}" ]; then
      { true </dev/tty; } 2>/dev/null || die "No terminal to ask for the password. Set ELASTIC_PASSWORD first."
      read -r -s -p "Password of the $ES_USER user: " ELASTIC_PASSWORD </dev/tty || die "Could not read the password."
      echo >&2
    fi
    if es_req GET /_security/_authenticate; then export ELASTIC_PASSWORD; return 0; fi
    if [ "$ES_CODE" = 401 ]; then
      tries=$((tries + 1))
      ELASTIC_PASSWORD=''
      [ "$tries" -ge 3 ] && die "Three wrong passwords for $ES_USER."
      warn "Elasticsearch says the password is wrong. Try again."
      continue
    fi
    die "Cannot log in to Elasticsearch at $ES_BASE (HTTP $ES_CODE): $ES_BODY
  Check ES_HOSTS and ES_CA in env.sh, and that a node answers on port $ES_PORT."
  done
}

# The node.name of the Elasticsearch node on this server (from the running node, else elasticsearch.yml)
es_local_node_name() {
  local me name
  me=$(es_local_host || true)
  if [ -n "$me" ] && ES_TO=$(es_url "$me") es_req GET '/_nodes/_local?filter_path=nodes.*.name'; then
    name=$(py 'print(next(iter(d["nodes"].values()))["name"] if d and d.get("nodes") else "")' <<<"$ES_BODY")
    [ -n "$name" ] && { echo "$name"; return; }
  fi
  name=$(yml_value /etc/elasticsearch/elasticsearch.yml node.name)
  case $name in '' | '${HOSTNAME}') name=$(hostname) ;; esac
  echo "$name"
}

# ---------------------------------------------------------------------------------------------
# The upgrade order of the Elasticsearch nodes (Elastic's rolling upgrade guide):
#   1 frozen, 2 cold, 3 warm, 4 hot, 5 other data nodes, 6 nodes that are neither data nor
#   master-eligible (ml, ingest, coordinating, transform), 7 master-eligible nodes.
# A node with several roles goes in the first group that applies. In each group the elected master goes last.
# ---------------------------------------------------------------------------------------------
PLAN_PY='
groups = ["", "frozen data", "cold data", "warm data", "hot data", "data", "other (ml, ingest, coordinating)", "master-eligible"]
def group(roles):
    r = set(roles)
    for n, role in ((1, "data_frozen"), (2, "data_cold"), (3, "data_warm"), (4, "data_hot")):
        if role in r:
            return n
    if any(x == "data" or x.startswith("data_") for x in r):
        return 5
    if not ({"master", "voting_only"} & r):
        return 6
    return 7
abbrev = {"data": "d", "data_content": "s", "data_hot": "h", "data_warm": "w", "data_cold": "c", "data_frozen": "f",
          "ingest": "i", "master": "m", "ml": "l", "remote_cluster_client": "r", "transform": "t", "voting_only": "v"}
master = a[0]
target = a[1]
rows = []
for nid, n in (d or {}).get("nodes", {}).items():
    g = group(n.get("roles", []))
    roles = "".join(sorted(abbrev.get(x, "?") for x in n.get("roles", []))) or "-"
    data = "yes" if g <= 5 else "no"
    label = "data" if "data" in n.get("roles", []) else groups[g]   # the generic data role: every tier
    rows.append((g, nid == master, n.get("name", nid), n.get("ip", "?"), roles, n.get("version", "?"), "*" if nid == master else "-", data, label))
rows.sort(key=lambda r: (r[0], r[1], r[2]))
for i, r in enumerate(rows, 1):
    print("\t".join([str(i), r[8], r[2], r[3], r[4], r[5], r[6], r[7], "done" if r[5] == target else "todo", str(r[0])]))
'

# es_plan: PLAN = one line per node in upgrade order:
#   order  group  name  ip  roles  version  master(*|-)  data(yes|no)  done|todo  group-number
es_plan() {
  local master
  es_req GET '/_cluster/state/master_node?filter_path=master_node' || return 1
  master=$(json_get master_node <<<"$ES_BODY")
  es_req GET '/_nodes?filter_path=nodes.*.name,nodes.*.roles,nodes.*.version,nodes.*.ip' || return 1
  PLAN=$(py "$PLAN_PY" "$master" "$TARGET_VERSION" <<<"$ES_BODY")
  [ -n "$PLAN" ]
}

# Print PLAN as a table, with the next node to upgrade marked
print_plan() {
  local next
  next=$(awk -F'\t' '$9 == "todo" {print $3; exit}' <<<"$PLAN")
  printf '      %-3s %-24s %-16s %-12s %-9s %-7s %s\n' '#' NODE IP ROLES VERSION MASTER STATE
  awk -F'\t' -v next_="$next" '{
    state = ($9 == "done") ? "done" : (($3 == next_) ? "<- NEXT" : "")
    printf "      %-3s %-24s %-16s %-12s %-9s %-7s %s\n", $1, $3, $4, $5, $6, ($7 == "*" ? "elected" : ""), state
  }' <<<"$PLAN"
}

# plan_wait_for NAME: the nodes that must be upgraded before NAME (empty = NAME may go now)
plan_wait_for() {
  awk -F'\t' -v me="$1" '
    { g[NR] = $10; n[NR] = $3; m[NR] = $7; s[NR] = $9 }
    $3 == me { mine = NR }
    END {
      if (!mine) { print "?"; exit }
      for (i = 1; i <= NR; i++) {
        if (i == mine || s[i] == "done") continue
        # an earlier group, or the same group when I am the elected master
        if ((g[i] != g[mine] && i < mine) || (g[i] == g[mine] && m[mine] == "*")) out = out n[i] " "
      }
      print out
    }' <<<"$PLAN"
}

# The distinct versions in the cluster, one per line
es_versions() { awk -F'\t' '{print $6}' <<<"$PLAN" | sort -uV; }

# ---------------------------------------------------------------------------------------------
# 9.5+: the cluster_state_encryption health indicator of every node (cluster-state-encryption.sh, postcheck.sh)
# ---------------------------------------------------------------------------------------------
encryption_check() {
  local h st ids all_ok=yes
  step "cluster_state_encryption on every node"
  for h in "${ES_HOSTS[@]}"; do
    if ! ES_TO=$(es_url "$h") es_req GET /_health_report/cluster_state_encryption; then
      fail "$h: no answer (HTTP $ES_CODE)"; all_ok=no; continue
    fi
    st=$(py 'print(d.get("indicators", {}).get("cluster_state_encryption", {}).get("status", "unknown"))' <<<"$ES_BODY")
    ids=$(py '
found = {}
def walk(x):
    if isinstance(x, dict):
        for k, v in x.items():
            if k in ("active_password_id", "metadata_password_id") and not isinstance(v, (dict, list)):
                found[k] = v
            walk(v)
    elif isinstance(x, list):
        for v in x:
            walk(v)
walk(d)
print(" ".join("%s=%s" % kv for kv in sorted(found.items())))
' <<<"$ES_BODY")
    if [ "$st" = green ] && [[ $ids == *"active_password_id=${PW_ID:-v1}"* ]]; then pass "$h: green, $ids"
    elif [ "$st" = green ]; then
      warn "$h: green, but the report shows ${ids:-no password id} (green is also what a node without a password reports). Run add there, then reload"
      all_ok=no
    else
      fail "$h: $st ${ids:+($ids)} $(py 'print(d.get("indicators", {}).get("cluster_state_encryption", {}).get("symptom", ""))' <<<"$ES_BODY")"
      all_ok=no
    fi
  done
  [ "$all_ok" = yes ] && pass "Cluster state encryption is set up on every node"
}
