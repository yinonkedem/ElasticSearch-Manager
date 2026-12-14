#!/usr/bin/env bash
# lib.sh - helpers shared by the elk-airgap scripts. It is sourced by them, never run on its own.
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

summary() {
  local color=$C_G
  [ "$N_WARN" -gt 0 ] && color=$C_Y
  [ "$N_FAIL" -gt 0 ] && color=$C_R
  printf '\n%sResult: %d passed, %d warnings, %d failed%s\n' "$color" "$N_PASS" "$N_WARN" "$N_FAIL" "$C_0"
  [ "$N_FAIL" -eq 0 ]
}

need_root() { [ "$(id -u)" -eq 0 ] || die "Run this as root (sudo -i first)."; }

# Stop on the first failed check: for install steps that must not continue on a FAIL.
stop_if_failed() { [ "$N_FAIL" -eq 0 ] || die "$N_FAIL check(s) failed above. Fix them, then run this script again."; }

# Ask y/N; returns 0 for yes. Reads the terminal even when stdin is redirected.
confirm() {
  local answer
  read -r -p "$1 [y/N] " answer </dev/tty || return 1
  [[ $answer =~ ^[Yy]([Ee][Ss])?$ ]]
}

# ---------------------------------------------------------------------------------------------
# env.sh and the role of this VM
# ---------------------------------------------------------------------------------------------
load_env() {
  ENV_FILE=${ELK_ENV:-$LIB_DIR/env.sh}
  [ -f "$ENV_FILE" ] || die "$ENV_FILE not found. Run: cp $LIB_DIR/env.example.sh $LIB_DIR/env.sh, then put in your values."
  # shellcheck source=env.example.sh
  . "$ENV_FILE"

  : "${ELASTIC_VERSION:?ELASTIC_VERSION is not set in env.sh}"
  : "${CLUSTER_NAME:?CLUSTER_NAME is not set in env.sh}"
  : "${KIBANA_IP:?KIBANA_IP is not set in env.sh}"
  : "${LOGSTASH_IP:?LOGSTASH_IP is not set in env.sh}"
  [ "${#ES_IPS[@]}" -ge 1 ] || die "ES_IPS is empty in env.sh"
  [ "${#ES_NAMES[@]}" -eq "${#ES_IPS[@]}" ] || die "ES_NAMES and ES_IPS in env.sh must have the same number of entries"

  ES_VERSION=${ES_VERSION:-$ELASTIC_VERSION}
  KIBANA_VERSION=${KIBANA_VERSION:-$ELASTIC_VERSION}
  LOGSTASH_VERSION=${LOGSTASH_VERSION:-$ELASTIC_VERSION}
  KIBANA_NAME=${KIBANA_NAME:-kibana}
  LOGSTASH_NAME=${LOGSTASH_NAME:-logstash}
  KIBANA_PUBLIC_URL=${KIBANA_PUBLIC_URL:-http://$KIBANA_IP:5601}
  KIBANA_PUBLIC_URL=${KIBANA_PUBLIC_URL%/}
  ES_DATA_DIR=${ES_DATA_DIR:-/var/lib/elasticsearch}
  ES_SNAPSHOT_DIR=${ES_SNAPSHOT_DIR:-}
  DISABLE_SWAP=${DISABLE_SWAP:-yes}
  LS_BEATS_PORT=${LS_BEATS_PORT:-5044}
  LS_TEST_PORT=${LS_TEST_PORT:-8080}
  LS_HEAP=${LS_HEAP:-1g}
  LS_QUEUE_MAX_BYTES=${LS_QUEUE_MAX_BYTES:-4gb}
  FIREWALL_ZONE=${FIREWALL_ZONE:-}
  SSH_USER=${SSH_USER:-$USER}
  REMOTE_DIR=${REMOTE_DIR:-/opt/elk-airgap}
  MIN_RAM_GB_ES=${MIN_RAM_GB_ES:-8}
  MIN_RAM_GB_KIBANA=${MIN_RAM_GB_KIBANA:-4}
  MIN_RAM_GB_LOGSTASH=${MIN_RAM_GB_LOGSTASH:-4}
  MIN_CPU=${MIN_CPU:-2}
  MIN_DISK_GB_ES=${MIN_DISK_GB_ES:-50}

  PKG_DIR=${PKG_DIR:-$BUNDLE_DIR/packages}
  CERTS_DIR=$BUNDLE_DIR/certs
  LOG_DIR=/var/log/elk-airgap

  local ip dup
  dup=$(printf '%s\n' "${ES_NAMES[@]}" | sort | uniq -d | head -n1)
  [ -z "$dup" ] || die "ES_NAMES in env.sh has '$dup' more than once. Each Elasticsearch node needs its own name."
  dup=$(printf '%s\n' "${ES_IPS[@]}" "$KIBANA_IP" "$LOGSTASH_IP" | sort | uniq -d | head -n1)
  [ -z "$dup" ] || die "The IP $dup is in env.sh more than once. Each of the servers needs its own IP."
  for ip in "${ES_IPS[@]}" "$KIBANA_IP" "$LOGSTASH_IP"; do
    is_ipv4 "$ip" || die "'$ip' in env.sh is not an IPv4 address. The scripts and the TLS checks need IP addresses."
  done
}

is_ipv4() { [[ $1 =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; }

# All IPv4 addresses of this VM, one per line. ELK_LOCAL_IP overrides it (for testing only).
local_ips() {
  if [ -n "${ELK_LOCAL_IP:-}" ]; then echo "$ELK_LOCAL_IP"; return; fi
  ip -o -4 addr show 2>/dev/null | awk '{split($4, a, "/"); print a[1]}'
}

# Sets ROLE (es|kibana|logstash), NODE_NAME, NODE_IP and, for es, NODE_INDEX (0 = first node).
detect_role() {
  ROLE='' NODE_NAME='' NODE_IP='' NODE_INDEX=''
  local ips i
  ips=$(local_ips)
  for i in "${!ES_IPS[@]}"; do
    if grep -qxF "${ES_IPS[$i]}" <<<"$ips"; then
      ROLE=es NODE_INDEX=$i NODE_NAME=${ES_NAMES[$i]} NODE_IP=${ES_IPS[$i]}
      return 0
    fi
  done
  if grep -qxF "$KIBANA_IP" <<<"$ips"; then ROLE=kibana NODE_NAME=$KIBANA_NAME NODE_IP=$KIBANA_IP; return 0; fi
  if grep -qxF "$LOGSTASH_IP" <<<"$ips"; then ROLE=logstash NODE_NAME=$LOGSTASH_NAME NODE_IP=$LOGSTASH_IP; return 0; fi
  return 1
}

require_role() {
  detect_role || die "None of this VM's IPs ($(local_ips | tr '\n' ' ')) is in env.sh. Check ES_IPS, KIBANA_IP and LOGSTASH_IP."
  [ -z "${1:-}" ] || [ "$ROLE" = "$1" ] || die "This script is for the $1 VM. This VM is $NODE_NAME ($ROLE)."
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

# ver_ge A B: true if version A >= version B
ver_ge() { [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -n1)" = "$2" ]; }

# A random secret of letters and digits (safe in YAML, shell and JSON)
random_secret() { LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c "${1:-32}"; }

# wait_for SECONDS DESCRIPTION COMMAND...: retry COMMAND every 5 s until it succeeds or time runs out
wait_for() {
  local limit=$1 what=$2 start=$SECONDS
  shift 2
  printf '  waiting for %s ' "$what"
  until "$@" >/dev/null 2>&1; do
    if [ $((SECONDS - start)) -ge "$limit" ]; then printf ' gave up after %ss\n' "$limit"; return 1; fi
    printf '.'
    sleep 5
  done
  printf ' ok (%ss)\n' "$((SECONDS - start))"
}

# True if DIR has nothing in it (a lost+found folder of a fresh filesystem does not count)
dir_is_empty() { [ -z "$(find "$1" -mindepth 1 -maxdepth 1 ! -name lost+found -print -quit 2>/dev/null)" ]; }

gb_free() { df -P -BG "$1" 2>/dev/null | awk 'NR==2 {gsub("G", "", $4); print $4}'; }
ram_gb()  { awk '/^MemTotal:/ {printf "%d", ($2 / 1048576) + 0.5}' /proc/meminfo; }

# Is a TCP port listening on this VM?
port_listening() { ss -Hltn "sport = :$1" 2>/dev/null | grep -q .; }

# Size like 4gb / 512mb / 1g -> whole GB, rounded up
size_to_gb() {
  local s=${1,,} n
  n=${s%%[a-z]*}
  case $s in
    *t|*tb) echo $((n * 1024)) ;;
    *g|*gb) echo "$n" ;;
    *m|*mb) echo $(((n + 1023) / 1024)) ;;
    *) echo 1 ;;
  esac
}

# ---------------------------------------------------------------------------------------------
# Network probes
# ---------------------------------------------------------------------------------------------
# tcp_probe HOST PORT [TIMEOUT] -> open | refused | noroute | timeout | dns | error
#   open     something listens: the path and the service are fine
#   refused  the host answered "nothing listens here": the path is fine, the service is not up (yet)
#   noroute  a firewall rejected it (firewalld does this for closed ports) or there is no route
#   timeout  no answer at all: usually a network firewall that drops packets, or the VM is down
tcp_probe() {
  local host=$1 port=$2 t=${3:-3} out rc
  out=$(timeout "$t" bash -c 'exec 3<>"/dev/tcp/$0/$1"' "$host" "$port" 2>&1)
  rc=$?
  if [ $rc -eq 0 ]; then echo open; return; fi
  if [ $rc -eq 124 ]; then echo timeout; return; fi
  case $out in
    *[Rr]efused*) echo refused ;;
    *"No route"* | *[Uu]nreachable*) echo noroute ;;
    *"not known"* | *"Name or service"* | *[Rr]esolv*) echo dns ;;
    *) echo error ;;
  esac
}

# tls_verify IP PORT CA_FILE: the certificate chains to CA_FILE and names this IP (what Kibana and Logstash check)
tls_verify() {
  local out
  out=$(timeout 10 openssl s_client -connect "$1:$2" -CAfile "$3" -verify_ip "$1" -verify_return_error </dev/null 2>&1)
  TLS_RESULT=$(grep -m1 'Verify return code' <<<"$out" | sed 's/^ *//')
  grep -q 'Verify return code: 0 (ok)' <<<"$out"
}

# ---------------------------------------------------------------------------------------------
# Elasticsearch REST calls
# ---------------------------------------------------------------------------------------------
ES_CA_SYSTEM=/etc/elasticsearch/certs/http_ca.crt

# The CA that signed the Elasticsearch HTTP certificates
es_ca_file() {
  local f
  if [ -n "${ES_CA:-}" ]; then echo "$ES_CA"; return; fi
  # ca-bundle.crt exists once use-own-cert.sh trust has run: the cluster's CA plus your own CA
  for f in "$CERTS_DIR/ca-bundle.crt" "$ES_CA_SYSTEM" /etc/kibana/certs/http_ca.crt /etc/logstash/certs/http_ca.crt; do
    [ -r "$f" ] && { echo "$f"; return; }
  done
  echo "$CERTS_DIR/http_ca.crt"
}

# The address to call: this node's own IP on an Elasticsearch node (every certificate names it,
# your own ones too, while "localhost" may be missing from those), else the first node that answers
es_base_url() {
  if [ -n "${ES_URL:-}" ]; then echo "$ES_URL"; return; fi
  if [ "${ROLE:-}" = es ] && port_listening 9200; then echo "https://$NODE_IP:9200"; return; fi
  local ip
  for ip in "${ES_IPS[@]}"; do
    if [ "$(tcp_probe "$ip" 9200 2)" = open ]; then echo "https://$ip:9200"; return; fi
  done
  echo "https://${ES_IPS[0]}:9200"
}

es_init() {
  ES_CA_FILE=${ES_CA_FILE:-$(es_ca_file)}
  ES_BASE=${ES_BASE:-$(es_base_url)}
  [ -r "$ES_CA_FILE" ] || die "CA file $ES_CA_FILE not found. Copy http_ca.crt from es node 1 (runbook Step 8.1)."
}

# curl config with the elastic user, fed through a pipe so the password never shows in 'ps'
_curl_auth() {
  local p=${ELASTIC_PASSWORD//\\/\\\\}
  p=${p//\"/\\\"}
  printf 'user = "elastic:%s"\n' "$p"
}

# es_req METHOD PATH [extra curl args]  -> ES_CODE (HTTP status) and ES_BODY; returns 0 on 2xx
#   JSON body:  es_req PUT /x -H 'Content-Type: application/json' -d '{...}'
#   secret body: printf '%s' "$json" | es_req PUT /x -H 'Content-Type: application/json' --data-binary @-
es_req() {
  local method=$1 path=$2 out
  shift 2
  out=$(curl -sS --max-time 60 -K <(_curl_auth) --cacert "$ES_CA_FILE" -X "$method" \
    -w '\n%{http_code}' "$ES_BASE$path" "$@" 2>&1)
  ES_CODE=${out##*$'\n'}
  ES_BODY=${out%$'\n'*}
  ES_BODY=${ES_BODY%$'\n'}
  [[ $ES_CODE =~ ^[0-9]{3}$ ]] || { ES_BODY=$out; ES_CODE=000; }
  [[ $ES_CODE == 2* ]]
}

# Ask for the elastic password (unless ELASTIC_PASSWORD is already set) and prove it works
need_elastic_password() {
  es_init
  local tries=0
  while :; do
    if [ -z "${ELASTIC_PASSWORD:-}" ]; then
      { true </dev/tty; } 2>/dev/null || die "No terminal to ask for the elastic password. Set ELASTIC_PASSWORD first."
      read -r -s -p "Password of the elastic user: " ELASTIC_PASSWORD </dev/tty || die "Could not read the password."
      echo >&2
    fi
    if es_req GET /_security/_authenticate; then return 0; fi
    if [ "$ES_CODE" = 401 ]; then
      tries=$((tries + 1))
      ELASTIC_PASSWORD=''
      [ "$tries" -ge 3 ] && die "Three wrong passwords for the elastic user."
      warn "Elasticsearch says the password is wrong. Try again."
      continue
    fi
    die "Cannot log in to Elasticsearch at $ES_BASE (HTTP $ES_CODE): $ES_BODY"
  done
}

# ---------------------------------------------------------------------------------------------
# YAML settings files: one block of lines that the scripts own
# ---------------------------------------------------------------------------------------------
# The scripts write their settings between these two markers, at the end of elasticsearch.yml,
# kibana.yml and logstash.yml. A line with the same key anywhere else in the file is commented
# out with '#elk-airgap# ', so no key is ever set twice. Re-running a script rewrites the block.
YML_BEGIN='# ----- BEGIN elk-airgap: managed by the scripts in rhel-vms/elk-airgap; change env.sh and re-run, do not edit -----'
YML_END='# ----- END elk-airgap -----'

# yml_set FILE KEY VALUE     sets KEY: VALUE inside the managed block
# yml_set FILE KEY "" unset  removes KEY from the block and comments it out elsewhere
yml_set() {
  local file=$1 key=$2 val=${3-} mode=${4:-set} tmp rc
  tmp=$(mktemp) || return 1
  awk -v key="$key" -v val="$val" -v mode="$mode" -v b="$YML_BEGIN" -v e="$YML_END" '
    function emit() { if (mode == "set") print key ": " val }
    $0 == b { inblk = 1; seen = 1; print; next }
    $0 == e { if (!done) emit(); done = 1; inblk = 0; print; next }
    index($0, key ":") == 1 {
      if (inblk) { if (!done) emit(); done = 1 }     # in the block: replace it where it is
      else print "#elk-airgap# " $0                    # anywhere else: comment it out
      next
    }
    { print }
    END { if (!seen) { print ""; print b; emit(); print e } }
  ' "$file" >"$tmp"
  rc=$?
  if [ $rc -eq 0 ] && ! cmp -s "$tmp" "$file"; then
    backup_once "$file"           # first change to this file in this run: keep a copy
    cat "$tmp" >"$file"           # cat > keeps the owner, group and mode of the original file
    rc=$?
  fi
  rm -f "$tmp"
  return $rc
}

# Print the managed block of FILE
yml_block() { awk -v b="$YML_BEGIN" -v e="$YML_END" '$0 == b {p = 1} p {print} $0 == e {p = 0}' "$1"; }

# Active (not commented) lines for KEY at the start of a line
yml_active() { grep -E "^${2//./\\.}:" "$1" 2>/dev/null; }

# Keep one copy of the file as it was before this run touched it
backup_once() {
  local f=$1 var
  var="BACKED_UP_$(echo "$f" | tr -c 'A-Za-z0-9' '_')"
  [ -n "${!var:-}" ] && return 0
  cp -p "$f" "$f.bak-elk-airgap-$(date +%Y%m%d-%H%M%S)"
  printf -v "$var" 1
}

# ---------------------------------------------------------------------------------------------
# Packages: checksum, signing key, signature
# ---------------------------------------------------------------------------------------------
ELASTIC_GPG_FPR=46095ACC8548582C1A2699A9D27D666CD88E42B4   # from Elastic's install docs

pkg_version() {
  case $1 in
    elasticsearch) echo "$ES_VERSION" ;;
    kibana) echo "$KIBANA_VERSION" ;;
    logstash) echo "$LOGSTASH_VERSION" ;;
  esac
}
pkg_file() { echo "$PKG_DIR/$1-$(pkg_version "$1")-x86_64.rpm"; }

# Installed version of an RPM, empty if not installed
installed_version() { rpm -q --qf '%{VERSION}' "$1" 2>/dev/null | grep -E '^[0-9]' || true; }

# check_package NAME: file present and SHA-512 matches Elastic's .sha512 file
check_package() {
  local f b
  f=$(pkg_file "$1")
  b=$(basename "$f")
  if [ ! -f "$f" ]; then fail "$b is not in $PKG_DIR"; return 1; fi
  if [ ! -f "$f.sha512" ]; then fail "$b.sha512 is not in $PKG_DIR (download it with the package)"; return 1; fi
  if (cd "$PKG_DIR" && sha512sum -c --status "$b.sha512" 2>/dev/null); then
    pass "$b: SHA-512 matches"
  else
    fail "$b: SHA-512 does NOT match $b.sha512 (damaged or incomplete copy)"
    return 1
  fi
}

# check_gpg_key_file: the key file is Elastic's key (fingerprint from the docs). The key is optional:
# without it the RPM signature is not checked, but the SHA-512 checksum still is.
check_gpg_key_file() {
  local k=$PKG_DIR/GPG-KEY-elasticsearch fpr home
  if [ ! -f "$k" ]; then
    warn "GPG-KEY-elasticsearch is not in $PKG_DIR (optional): the RPM signature is not checked, the SHA-512 checksum is"
    return 0
  fi
  if ! command -v gpg >/dev/null; then warn "gpg is not installed: cannot read the key's fingerprint"; return 0; fi
  home=$(mktemp -d)
  fpr=$(GNUPGHOME=$home gpg --batch --with-colons --show-keys "$k" 2>/dev/null | awk -F: '$1 == "fpr" {print $10; exit}')
  rm -rf "$home"
  if [ "$fpr" = "$ELASTIC_GPG_FPR" ]; then
    pass "GPG-KEY-elasticsearch has Elastic's fingerprint"
  elif [ -z "$fpr" ]; then
    warn "Could not read the fingerprint of GPG-KEY-elasticsearch (old gpg?)"
  else
    fail "GPG-KEY-elasticsearch has fingerprint $fpr, not Elastic's $ELASTIC_GPG_FPR"
    return 1
  fi
}

# import_gpg_key: add Elastic's key to the RPM database (once). RHEL 9 and later refuse it,
# because Elastic's key is SHA-1 signed; then the packages are verified by SHA-512 only.
import_gpg_key() {
  if rpm -q gpg-pubkey-d88e42b4 >/dev/null 2>&1; then pass "Elastic's signing key is in the RPM database"; return 0; fi
  [ -f "$PKG_DIR/GPG-KEY-elasticsearch" ] || return 0   # no key file: already reported by check_gpg_key_file
  if rpm --import "$PKG_DIR/GPG-KEY-elasticsearch" 2>/dev/null; then
    pass "Imported Elastic's signing key into the RPM database"
  else
    warn "rpm refused Elastic's signing key (RHEL 9+ rejects its SHA-1 signature). The SHA-512 check above still protects you."
  fi
}

# check_signature NAME: rpm's own digest and signature check of the package file
check_signature() {
  local f out
  f=$(pkg_file "$1")
  out=$(rpm -K "$f" 2>&1)
  if grep -q 'digests signatures OK' <<<"$out"; then
    pass "$(basename "$f"): RPM signature OK"
  elif grep -q 'digests SIGNATURES NOT OK' <<<"$out"; then
    info "$(basename "$f"): signature not verified (Elastic's key is not imported); internal digests OK"
  else
    fail "$(basename "$f"): rpm -K says: $out"
    return 1
  fi
}

verify_package() { check_package "$1" && check_gpg_key_file && import_gpg_key && check_signature "$1"; }

# /tmp mounted noexec breaks the Java native libraries of Elasticsearch and Logstash
tmp_is_noexec() { findmnt -no OPTIONS --target /tmp 2>/dev/null | tr ',' '\n' | grep -qx noexec; }

# Copy the cluster CA from the bundle (or this node) to DEST, owned root:GROUP, mode 640
# fetch_ca_from_cluster: take the cluster's CA from the certificate chain an Elasticsearch node presents
# on 9200, show its fingerprint, and keep it in CERTS_DIR only if you confirm it matches node 1's.
fetch_ca_from_cluster() {
  local ip tmp f subj iss ca fpr
  command -v openssl >/dev/null || return 1
  { true </dev/tty; } 2>/dev/null || { warn "No terminal to confirm the CA fingerprint on"; return 1; }
  for ip in "${ES_IPS[@]}"; do
    tmp=$(mktemp -d)
    timeout 15 openssl s_client -connect "$ip:9200" -showcerts </dev/null 2>/dev/null |
      awk -v d="$tmp" '/-----BEGIN CERTIFICATE-----/ {n++; f = d "/c" n ".pem"} f {print > f} /-----END CERTIFICATE-----/ {f = ""}'
    ca=''
    for f in "$tmp"/c*.pem; do
      [ -f "$f" ] || continue
      subj=$(openssl x509 -noout -subject -nameopt RFC2253 -in "$f" 2>/dev/null | sed 's/^subject= *//')
      iss=$(openssl x509 -noout -issuer -nameopt RFC2253 -in "$f" 2>/dev/null | sed 's/^issuer= *//')
      [ -n "$subj" ] && [ "$subj" = "$iss" ] && ca=$f   # self-signed = the CA
    done
    if [ -n "$ca" ] && tls_verify "$ip" 9200 "$ca"; then
      fpr=$(ca_fingerprint "$ca")
      echo
      echo "  The cluster CA, as $ip:9200 presents it:"
      echo "    $(openssl x509 -noout -subject -in "$ca" | sed 's/^subject= *//')"
      printf '    SHA-256 fingerprint: %s%s%s\n' "$C_B" "$fpr" "$C_0"
      echo "  Compare it with the fingerprint that install-elasticsearch.sh showed on ${ES_NAMES[0]}"
      echo "  (or run there: openssl x509 -noout -fingerprint -sha256 -in $ES_CA_SYSTEM)"
      if confirm "  Is it the same?"; then
        install -D -m 644 "$ca" "$CERTS_DIR/http_ca.crt"
        rm -rf "$tmp"
        pass "Cluster CA taken from $ip and confirmed by you"
        return 0
      fi
      rm -rf "$tmp"
      die "Fingerprints differ: stop. Copy http_ca.crt from ${ES_NAMES[0]} by hand (runbook, Troubleshooting)."
    fi
    rm -rf "$tmp"
  done
  return 1
}

install_ca() {
  local dest=$1 group=$2 src=$CERTS_DIR/http_ca.crt
  [ -r "$src" ] || src=$(es_ca_file)
  if [ ! -r "$src" ]; then
    fetch_ca_from_cluster ||
      die "Could not get the CA from the cluster. Copy /opt/elk-airgap/certs/http_ca.crt from ${ES_NAMES[0]} to $CERTS_DIR/ on this server (runbook, Troubleshooting)."
    src=$CERTS_DIR/http_ca.crt
  fi
  if [ "$(readlink -f "$src")" != "$(readlink -f "$dest")" ]; then
    install -D -o root -g "$group" -m 640 "$src" "$dest"
  fi
  chown "root:$group" "$dest" && chmod 640 "$dest"
  pass "CA in place: $dest (SHA-256 $(ca_fingerprint "$dest"))"
}

ca_fingerprint() { openssl x509 -noout -fingerprint -sha256 -in "$1" 2>/dev/null | cut -d= -f2; }

es_https_hosts_json() {  # ["https://ip1:9200","https://ip2:9200",...]
  local ip out=''
  for ip in "${ES_IPS[@]}"; do out+="\"https://$ip:9200\","; done
  echo "[${out%,}]"
}
