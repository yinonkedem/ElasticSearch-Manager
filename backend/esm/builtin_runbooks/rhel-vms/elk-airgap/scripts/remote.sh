#!/usr/bin/env bash
# remote.sh - optional: drive the 5 VMs from the jump host over SSH instead of logging in to each one.
#
#   ./remote.sh copy                     copy the bundle to REMOTE_DIR on every VM (each VM gets only its own RPM)
#   ./remote.sh run SCRIPT [ARGS]        run scripts/SCRIPT with sudo on every VM, one after another
#   ./remote.sh run SCRIPT --on IP ...   ... only on these VMs
#   ./remote.sh ca                       fetch http_ca.crt from es node 1 and copy it to the Kibana and Logstash VMs
#
# Examples:  ./remote.sh copy
#            ./remote.sh run preflight.sh
#            ./remote.sh run prepare-os.sh
#            ./remote.sh run check-network.sh
# Needs: SSH as SSH_USER (env.sh) to every VM, and sudo there (it may ask for the sudo password).
# The install scripts are interactive (token, passwords): run those on each VM as the runbook shows.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
load_env

ALL_IPS=("${ES_IPS[@]}" "$KIBANA_IP" "$LOGSTASH_IP")
SSH_OPTS=(-o ConnectTimeout=10)
name_of() {
  local i
  for i in "${!ES_IPS[@]}"; do [ "${ES_IPS[$i]}" = "$1" ] && { echo "${ES_NAMES[$i]}"; return; }; done
  [ "$1" = "$KIBANA_IP" ] && { echo "$KIBANA_NAME"; return; }
  [ "$1" = "$LOGSTASH_IP" ] && { echo "$LOGSTASH_NAME"; return; }
  echo "$1"
}

pkg_of() {
  [ "$1" = "$KIBANA_IP" ] && { echo kibana; return; }
  [ "$1" = "$LOGSTASH_IP" ] && { echo logstash; return; }
  echo elasticsearch
}

cmd=${1:-}
shift || true
case $cmd in
  copy)
    # Each VM gets the scripts, the config templates, the CA (if fetched) and only ITS package
    for ip in "${ALL_IPS[@]}"; do
      step "$(name_of "$ip") ($ip)"
      pkg=$(pkg_of "$ip")
      rpmf=packages/$(basename "$(pkg_file "$pkg")")
      for f in "$rpmf" "$rpmf.sha512" packages/GPG-KEY-elasticsearch; do
        [ -f "$BUNDLE_DIR/$f" ] || { fail "$f is missing on this jump host"; continue 2; }
      done
      files=(scripts config "$rpmf" "$rpmf.sha512" packages/GPG-KEY-elasticsearch)
      [ -f "$BUNDLE_DIR/certs/http_ca.crt" ] && files+=(certs)
      tarball=$(mktemp /tmp/elk-airgap-bundle.XXXXXX.tar)
      tar -C "$BUNDLE_DIR" -cf "$tarball" "${files[@]}"
      if scp -q "${SSH_OPTS[@]}" "$tarball" "$SSH_USER@$ip:/tmp/elk-airgap-bundle.tar" &&
        ssh -t "${SSH_OPTS[@]}" "$SSH_USER@$ip" \
          "sudo install -d -m 755 '$REMOTE_DIR' && sudo tar -C '$REMOTE_DIR' --no-same-owner -xf /tmp/elk-airgap-bundle.tar && rm -f /tmp/elk-airgap-bundle.tar"; then
        pass "Copied to $REMOTE_DIR ($pkg $(pkg_version "$pkg"), $(du -h "$tarball" | cut -f1))"
      else
        fail "Copy failed"
      fi
      rm -f "$tarball"
    done
    ;;
  run)
    script=${1:-}
    [ -n "$script" ] || die "Which script? Example: ./remote.sh run preflight.sh"
    [ -f "$LIB_DIR/$script" ] || die "No script $script in $LIB_DIR"
    shift
    targets=("${ALL_IPS[@]}") args=()
    while [ $# -gt 0 ]; do
      if [ "$1" = --on ]; then shift; targets=("$@"); break; fi
      args+=("$1"); shift
    done
    for ip in "${targets[@]}"; do
      step "$(name_of "$ip") ($ip): $script ${args[*]:-}"
      if ssh -t "${SSH_OPTS[@]}" "$SSH_USER@$ip" "sudo bash '$REMOTE_DIR/scripts/$script' ${args[*]:-}"; then
        pass "$(name_of "$ip"): $script finished OK"
      else
        fail "$(name_of "$ip"): $script reported problems (see above)"
      fi
    done
    ;;
  ca)
    mkdir -p "$BUNDLE_DIR/certs"
    scp -q "${SSH_OPTS[@]}" "$SSH_USER@${ES_IPS[0]}:$REMOTE_DIR/certs/http_ca.crt" "$BUNDLE_DIR/certs/http_ca.crt" ||
      die "Could not fetch $REMOTE_DIR/certs/http_ca.crt from ${ES_NAMES[0]}. Did install-elasticsearch.sh finish there?"
    pass "Fetched http_ca.crt from ${ES_NAMES[0]} (SHA-256 $(ca_fingerprint "$BUNDLE_DIR/certs/http_ca.crt"))"
    for ip in "$KIBANA_IP" "$LOGSTASH_IP"; do
      if scp -q "${SSH_OPTS[@]}" "$BUNDLE_DIR/certs/http_ca.crt" "$SSH_USER@$ip:/tmp/http_ca.crt" &&
        ssh -t "${SSH_OPTS[@]}" "$SSH_USER@$ip" "sudo install -D -m 644 /tmp/http_ca.crt '$REMOTE_DIR/certs/http_ca.crt' && rm -f /tmp/http_ca.crt"; then
        pass "$(name_of "$ip"): $REMOTE_DIR/certs/http_ca.crt"
      else
        fail "$(name_of "$ip"): copy failed"
      fi
    done
    ;;
  *) sed -n '2,15p' "$0"; exit 1 ;;
esac
summary
