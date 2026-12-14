#!/usr/bin/env bash
# use-own-cert.sh - serve Elasticsearch HTTPS (port 9200) with your organization's certificates.
# Run as root. The order matters, so nothing loses its connection on the way:
#
#   1. ./use-own-cert.sh check   ~/es-node1.pfx         an Elasticsearch node, optional, changes nothing:
#                                                       what is in a PFX file (asks its password)
#   2. ./use-own-cert.sh trust   ~/root-ca.cer [~/intermediate-ca.cer]
#                                                       ALL 5 servers: trust your CA next to the cluster's
#                                                       own CA (restarts Kibana and Logstash once)
#   3. ./use-own-cert.sh install ~/es-node1.pfx         each Elasticsearch node, ONE AT A TIME: switch
#                                                       9200 to this node's certificate and restart it
#      ./use-own-cert.sh undo                           an Elasticsearch node: back to the automatic certificate
#
# Port 9300, between the nodes, keeps its automatic certificates: only the 3 nodes ever see it.
# Each PFX must hold one private key and a certificate that names the node's IP; it is stored as
# /etc/elasticsearch/certs/own/http.p12 and its password goes into the Elasticsearch keystore.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
need_root
load_env
require_role

CMD=${1:-}
shift || true
YML=/etc/elasticsearch/elasticsearch.yml
OWN_DIR=/etc/elasticsearch/certs/own
OWN_P12=$OWN_DIR/http.p12
AUTO_PW_SAVED=$OWN_DIR/.auto-http-keystore-password
ES_KS=/usr/share/elasticsearch/bin/elasticsearch-keystore
PW_SETTING=xpack.security.http.ssl.keystore.secure_password
OWN_CA=$CERTS_DIR/own-ca.crt          # your CA certificate(s), as given to "trust"
BUNDLE=$CERTS_DIR/ca-bundle.crt       # the cluster's CA + your CA: what the scripts trust
MARK='#elk-airgap-own# '              # prefix of the RPM's http.ssl lines while your certificate is in use
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

usage() { sed -n '2,19p' "$0"; exit 1; }

# ---------------------------------------------------------------------------------------------
# Certificate helpers
# ---------------------------------------------------------------------------------------------
# split_pem FILE DIR: one file per certificate, DIR/c1.pem, DIR/c2.pem ... (in file order)
split_pem() {
  mkdir -p "$2"
  tr -d '\r' <"$1" | awk -v d="$2" '/-----BEGIN CERTIFICATE-----/ {n++; f = sprintf("%s/c%02d.pem", d, n)} f {print > f} /-----END CERTIFICATE-----/ {f = ""}'
}

# add_certs FILE OUT: append the certificates of FILE (PEM with one or more, or a single DER .cer)
add_certs() {
  if grep -q -- '-----BEGIN CERTIFICATE-----' "$1" 2>/dev/null; then
    tr -d '\r' <"$1" | sed -n '/-----BEGIN CERTIFICATE-----/,/-----END CERTIFICATE-----/p' >>"$2"
  else
    openssl x509 -inform DER -in "$1" >>"$2" 2>/dev/null
  fi
}

subject_of() { openssl x509 -noout -subject -nameopt RFC2253 -in "$1" | sed 's/^subject= *//'; }
issuer_of()  { openssl x509 -noout -issuer -nameopt RFC2253 -in "$1" | sed 's/^issuer= *//'; }
end_of()     { openssl x509 -noout -enddate -in "$1" | cut -d= -f2; }
days_left()  { echo $(( ($(date -d "$(end_of "$1")" +%s) - $(date +%s)) / 86400 )); }
is_ca()      { openssl x509 -noout -text -in "$1" | grep -A1 'Basic Constraints' | grep -q 'CA:TRUE'; }
san_ips()    { openssl x509 -noout -text -in "$1" | grep -o 'IP Address:[0-9.]*' | cut -d: -f2 | tr '\n' ' '; }
san_dns()    { openssl x509 -noout -text -in "$1" | grep -o 'DNS:[^,]*' | cut -d: -f2 | tr -d ' ' | tr '\n' ' '; }

keytool_bin() {
  local k=/usr/share/elasticsearch/jdk/bin/keytool
  [ -x "$k" ] || k=$(command -v keytool) || die "keytool not found. Run this on an Elasticsearch node (keytool comes with it)."
  echo "$k"
}

# read_pfx FILE: asks the password once (PFX_PW), checks the file holds exactly one private key,
# and writes WORK/chain.pem (that key's certificate chain, leaf first) and WORK/all.pem (every cert)
read_pfx() {
  local f=$1 out kt keys
  [ -r "$f" ] || die "Cannot read $f"
  kt=$(keytool_bin)
  if [ -z "${PFX_PW+x}" ]; then
    { true </dev/tty; } 2>/dev/null || die "No terminal to ask for the PFX password. Set PFX_PW."
    read -r -s -p "  Password of $(basename "$f"): " PFX_PW </dev/tty
    echo
  fi
  export PFX_PW
  # Java's keytool opens every PFX that Windows makes, old encryption included (openssl 3 may not)
  out=$("$kt" -list -rfc -keystore "$f" -storetype PKCS12 -storepass:env PFX_PW 2>&1) ||
    die "Cannot open $(basename "$f"): $(grep -m1 -iE 'error|exception' <<<"$out" | cut -c1-160) (wrong password?)"
  keys=$(grep -c 'Entry type: PrivateKeyEntry' <<<"$out")
  [ "$keys" -eq 1 ] || die "$(basename "$f") holds $keys private keys. It must hold exactly one: this node's."
  awk '/^Alias name:/ {k = 0} /Entry type: PrivateKeyEntry/ {k = 1} k' <<<"$out" |
    sed -n '/-----BEGIN CERTIFICATE-----/,/-----END CERTIFICATE-----/p' >"$WORK/chain.pem"
  sed -n '/-----BEGIN CERTIFICATE-----/,/-----END CERTIFICATE-----/p' <<<"$out" >"$WORK/all.pem"
  split_pem "$WORK/chain.pem" "$WORK/chain"
  LEAF=$WORK/chain/c01.pem
  [ -s "$LEAF" ] || die "No certificate found for the private key in $(basename "$f")"
}

# show_leaf: what the node certificate says, and whether it belongs to this node
show_leaf() {
  local ips dns d i other=''
  ips=$(san_ips "$LEAF")
  dns=$(san_dns "$LEAF")
  d=$(days_left "$LEAF")
  info "Certificate: $(subject_of "$LEAF")"
  info "Issued by:   $(issuer_of "$LEAF")"
  info "Names:       IPs ${ips:-none}| DNS ${dns:-none}"
  info "Valid until: $(end_of "$LEAF")"
  info "Chain in the file: $(find "$WORK/chain" -name 'c*.pem' | wc -l) certificate(s) (the node's, then its issuers)"
  if [ "$d" -lt 0 ]; then fail "The certificate has expired"
  elif [ "$d" -lt 30 ]; then warn "The certificate expires in $d days"
  else pass "The certificate is valid for $d more days"; fi
  if [ "$ROLE" = es ]; then
    if grep -qw -- "$NODE_IP" <<<"$ips"; then
      pass "It names this node's IP, $NODE_IP"
    else
      for i in "${!ES_IPS[@]}"; do grep -qw -- "${ES_IPS[$i]}" <<<"$ips" && other=${ES_NAMES[$i]}; done
      if [ -n "$other" ]; then fail "This is $other's certificate, not $NODE_NAME's (it names ${other}'s IP)"
      else fail "It does not name this node's IP, $NODE_IP: Kibana and Logstash would reject it"; fi
    fi
  fi
}

# verify_leaf: the chain leads to your CA, names this IP, and allows server use
verify_leaf() {
  local out untrusted=()
  [ -s "$OWN_CA" ] || die "Your CA is not trusted on this server yet: run ./use-own-cert.sh trust <CA file> first (on all 5 servers)."
  [ "$(find "$WORK/chain" -name 'c*.pem' | wc -l)" -gt 1 ] && untrusted=(-untrusted "$WORK/chain.pem")
  out=$(openssl verify -CAfile "$OWN_CA" "${untrusted[@]}" -purpose sslserver -verify_ip "$NODE_IP" "$LEAF" 2>&1)
  if grep -q ': OK$' <<<"$out"; then
    pass "Signed by your CA ($(basename "$OWN_CA")), valid for $NODE_IP, allowed for servers"
  else
    fail "Not accepted against your CA: $(grep -m1 -i 'error' <<<"$out" | sed 's/^.*error [0-9]* at [0-9]* depth lookup: //')"
  fi
}

own_cert_active() { yml_active "$YML" xpack.security.http.ssl.keystore.path | grep -q 'certs/own/'; }

# The keystore tool runs as root: keep the file readable by Elasticsearch, as the RPM set it
fix_keystore_owner() { chown root:elasticsearch /etc/elasticsearch/elasticsearch.keystore && chmod 660 /etc/elasticsearch/elasticsearch.keystore; }

restart_es_and_wait() {
  echo "  Restarting Elasticsearch on $NODE_NAME (systemctl waits until it is ready) ..."
  systemctl restart elasticsearch || return 1
  in_cluster() { es_req GET "/_cat/nodes?h=name" && grep -qx "$NODE_NAME" <<<"$ES_BODY"; }
  wait_for 180 "$NODE_NAME to be back in the cluster" in_cluster
}

# ---------------------------------------------------------------------------------------------
do_check() {
  [ $# -eq 1 ] || usage
  [ "$ROLE" = es ] || die "Run check on an Elasticsearch node (it needs the keytool that comes with Elasticsearch)."
  step "What is in $(basename "$1")"
  read_pfx "$1"
  show_leaf
  local n roots=0 c
  split_pem "$WORK/all.pem" "$WORK/all"
  n=0
  for c in "$WORK"/all/c*.pem; do
    [ -f "$c" ] || continue
    is_ca "$c" || continue
    n=$((n + 1))
    [ "$(subject_of "$c")" = "$(issuer_of "$c")" ] && roots=$((roots + 1))
    info "CA in the file: $(subject_of "$c") (until $(end_of "$c"))"
  done
  if [ "$n" -gt 0 ]; then
    : >"$WORK/cas.pem"
    for c in "$WORK"/all/c*.pem; do is_ca "$c" && cat "$c" >>"$WORK/cas.pem"; done
    install -D -m 644 "$WORK/cas.pem" "$CERTS_DIR/ca-from-pfx.crt"
    pass "The $n CA certificate(s) in the file are saved in $CERTS_DIR/ca-from-pfx.crt"
    [ "$roots" -gt 0 ] && info "It includes your root CA: you can give this file to 'trust' on all 5 servers" ||
      warn "No root CA in the file: for 'trust' you also need your organization's root CA certificate"
  else
    warn "No CA certificates in the file: for 'trust' you need your organization's CA certificate(s)"
  fi
  [ -s "$OWN_CA" ] && verify_leaf
  summary
}

# ---------------------------------------------------------------------------------------------
do_trust() {
  [ $# -ge 1 ] || usage
  step "Trust your CA on $NODE_NAME ($ROLE)"
  local f c n=0 cluster_ca new_bundle
  : >"$WORK/own.pem"
  for f in "$@"; do
    [ -r "$f" ] || die "Cannot read $f"
    add_certs "$f" "$WORK/own.pem" || die "$f is not a certificate (PEM or DER .cer)"
  done
  split_pem "$WORK/own.pem" "$WORK/own"
  for c in "$WORK"/own/c*.pem; do
    [ -f "$c" ] || continue
    n=$((n + 1))
    if is_ca "$c"; then pass "CA: $(subject_of "$c") (until $(end_of "$c"), SHA-256 $(ca_fingerprint "$c" | cut -c1-23)...)"
    else warn "Not a CA certificate: $(subject_of "$c"). Give the CA that signed the node certificates, not a node certificate."; fi
  done
  [ "$n" -gt 0 ] || die "No certificate found in: $*"
  install -D -m 644 "$WORK/own.pem" "$OWN_CA"

  # The cluster's own CA: kept apart once, so a re-run always rebuilds the same bundle
  case $ROLE in
    es) cluster_ca=$ES_CA_SYSTEM ;;
    kibana | logstash)
      cluster_ca=/etc/$ROLE/certs/cluster-ca.crt
      [ -f "$cluster_ca" ] || cp -p "/etc/$ROLE/certs/http_ca.crt" "$cluster_ca" ||
        die "/etc/$ROLE/certs/http_ca.crt not found: install $ROLE first"
      ;;
  esac
  cat "$cluster_ca" "$OWN_CA" >"$WORK/bundle.pem"
  install -D -m 644 "$WORK/bundle.pem" "$BUNDLE"
  pass "Trusted from now on: the cluster's CA + yours ($BUNDLE)"

  if [ "$ROLE" = kibana ] || [ "$ROLE" = logstash ]; then
    new_bundle=/etc/$ROLE/certs/http_ca.crt
    if cmp -s "$WORK/bundle.pem" "$new_bundle"; then
      pass "$ROLE already trusts both: no restart needed"
    else
      cat "$WORK/bundle.pem" >"$new_bundle"
      chown "root:$ROLE" "$new_bundle" && chmod 640 "$new_bundle"
      systemctl restart "$ROLE" && pass "$ROLE restarted to load both CAs"
      if [ "$ROLE" = kibana ]; then
        ES_CA_FILE=$BUNDLE
        need_elastic_password
        kb_up() { curl -s --max-time 10 -K <(_curl_auth) http://127.0.0.1:5601/api/status | json_get status.overall.level | grep -qx available; }
        wait_for 300 "Kibana to be available again" kb_up && pass "Kibana is available" || fail "Kibana is not available: tail /var/log/kibana/kibana.log"
      else
        ls_up() { curl -s --max-time 5 http://127.0.0.1:9600/_node/pipelines/main | grep -q '"main"'; }
        wait_for 180 "pipeline main to run again" ls_up && pass "Logstash pipeline main is running" || fail "Logstash did not come back: tail /var/log/logstash/logstash-plain.log"
      fi
    fi
  fi
  summary
  echo "Next: when 'trust' has run on all 5 servers, ./use-own-cert.sh install <its .pfx> on each Elasticsearch node, one at a time."
}

# ---------------------------------------------------------------------------------------------
do_install() {
  [ $# -eq 1 ] || usage
  [ "$ROLE" = es ] || die "install runs on the Elasticsearch nodes. On Kibana and Logstash, 'trust' is all they need."
  local pfx=$1 status
  step "1. The certificate for $NODE_NAME ($NODE_IP)"
  read_pfx "$pfx"
  show_leaf
  verify_leaf
  stop_if_failed

  step "2. Before the switch"
  ES_CA_FILE=$BUNDLE
  [ -s "$BUNDLE" ] || die "$BUNDLE is missing: run ./use-own-cert.sh trust first"
  need_elastic_password
  es_req GET /_cluster/health
  status=$(json_get status <<<"$ES_BODY")
  if [ "$status" = green ]; then pass "Cluster is green"
  else fail "Cluster is $status. Switch certificates on a green cluster only, one node at a time."; fi
  stop_if_failed
  echo "  Kibana and Logstash must trust your CA before this node switches, or they lose this node."
  confirm "  Did './use-own-cert.sh trust' finish on kibana1 and logstash1 (and the other servers)?" ||
    die "Run trust there first, then this again."

  step "3. Install it"
  install -d -o root -g elasticsearch -m 750 "$OWN_DIR"
  install -o root -g elasticsearch -m 640 "$pfx" "$OWN_P12"
  pass "Stored as $OWN_P12 (root:elasticsearch, 640)"
  # Keep the automatic keystore's password once, so 'undo' can switch back
  if [ ! -s "$AUTO_PW_SAVED" ] && ! own_cert_active; then
    (umask 077 && "$ES_KS" show "$PW_SETTING" >"$AUTO_PW_SAVED" 2>/dev/null) ||
      die "Could not read $PW_SETTING from the Elasticsearch keystore"
    pass "Saved the automatic certificate's keystore password for 'undo' ($AUTO_PW_SAVED, root only)"
  fi
  printf '%s' "$PFX_PW" | "$ES_KS" add -f -x "$PW_SETTING" >/dev/null || die "Could not store the PFX password in the Elasticsearch keystore"
  fix_keystore_owner
  pass "PFX password stored in the Elasticsearch keystore ($PW_SETTING)"
  backup_once "$YML"
  # The RPM wrote "xpack.security.http.ssl:" as a block of indented lines: comment it out
  # with a marker that 'undo' removes, and set the same settings in the managed block instead.
  if grep -q '^xpack.security.http.ssl:' "$YML"; then
    awk -v m="$MARK" '
      /^xpack\.security\.http\.ssl:/ {print m $0; blk = 1; next}
      blk && /^[ \t]+[^ \t]/ {print m $0; next}
      {blk = 0; print}' "$YML" >"$WORK/yml" && cat "$WORK/yml" >"$YML"
  fi
  yml_set "$YML" xpack.security.http.ssl.enabled true
  yml_set "$YML" xpack.security.http.ssl.keystore.path certs/own/http.p12
  yml_block "$YML" | grep 'http.ssl' | sed 's/^/    /'

  step "4. Restart and check"
  if ! restart_es_and_wait; then
    tail -n 20 "/var/log/elasticsearch/$CLUSTER_NAME.log" 2>/dev/null | cut -c1-300
    echo "  Elasticsearch did not come back with the new certificate. Switching back to the automatic one ..."
    do_undo_quiet
    die "Back on the automatic certificate. The log lines above say what Elasticsearch did not like."
  fi
  pass "$NODE_NAME is back in the cluster"
  if tls_verify "$NODE_IP" 9200 "$OWN_CA"; then pass "Port 9200 now presents your certificate (verified against your CA and $NODE_IP)"
  else fail "Port 9200 does not present your certificate: ${TLS_RESULT:-no answer}"; fi
  green() { es_req GET /_cluster/health && [ "$(json_get status <<<"$ES_BODY")" = green ]; }
  wait_for 600 "the cluster to be green" green && pass "Cluster is green" || warn "Not green yet: wait for green before the next node (./check.sh cluster)"
  summary || exit 1
  echo
  if confirm "  Delete the uploaded $(basename "$pfx")? It holds the private key; the copy in $OWN_DIR is the one in use."; then
    rm -f -- "$pfx" && echo "  Deleted $pfx"
  fi
  echo "Next: the next Elasticsearch node, the same way. When all are done: ./check.sh on all 5 servers."
}

# ---------------------------------------------------------------------------------------------
# Back to the RPM's automatic certificate (also used when a restart with your certificate fails)
do_undo_quiet() {
  [ -s "$AUTO_PW_SAVED" ] || die "No saved keystore password in $AUTO_PW_SAVED: nothing to undo"
  tr -d '\n' <"$AUTO_PW_SAVED" | "$ES_KS" add -f -x "$PW_SETTING" >/dev/null || die "Could not restore $PW_SETTING"
  fix_keystore_owner
  yml_set "$YML" xpack.security.http.ssl.keystore.path "" unset
  yml_set "$YML" xpack.security.http.ssl.enabled "" unset
  sed -i "s/^$MARK//" "$YML"
  restart_es_and_wait || die "Elasticsearch did not start on the automatic certificate either: journalctl -u elasticsearch -n 50"
}

do_undo() {
  [ "$ROLE" = es ] || die "undo runs on an Elasticsearch node."
  step "Back to the automatic certificate on $NODE_NAME"
  ES_CA_FILE=$(es_ca_file)
  need_elastic_password
  do_undo_quiet
  pass "$NODE_NAME is back in the cluster"
  if tls_verify "$NODE_IP" 9200 "$ES_CA_SYSTEM"; then pass "Port 9200 presents the automatic certificate again"
  else fail "Port 9200: ${TLS_RESULT:-no answer}"; fi
  summary
}

case $CMD in
  check) do_check "$@" ;;
  trust) do_trust "$@" ;;
  install) do_install "$@" ;;
  undo) do_undo ;;
  *) usage ;;
esac
