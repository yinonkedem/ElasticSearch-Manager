#!/usr/bin/env bash
# install-elasticsearch.sh - install, configure and start Elasticsearch on this node. Run as root.
#
#   Node 1 (the first IP in ES_IPS):  ./install-elasticsearch.sh
#   Nodes 2 and 3:                    ./install-elasticsearch.sh          (asks for the token)
#                                     ./install-elasticsearch.sh TOKEN
#
# Node 1 starts a new cluster with the security that the RPM sets up by itself (TLS on both layers,
# an elastic password). Nodes 2 and 3 join it with a node enrollment token from node 1, as in
# Elastic's self-managed tutorial. Then the script writes the cluster settings, starts the node and
# checks it. Safe to run again: finished steps are skipped and the settings are re-applied.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
need_root
load_env
require_role es

TOKEN=${1:-}
YML=/etc/elasticsearch/elasticsearch.yml
SYSCONFIG=/etc/sysconfig/elasticsearch
ENROLLED_MARK=/etc/elasticsearch/.elk-airgap-enrolled
ES_BIN=/usr/share/elasticsearch/bin
first=no
[ "$NODE_INDEX" -eq 0 ] && first=yes
install -d -m 700 "$LOG_DIR"

# Has this node ever started? (Then it already belongs to a cluster.)
data_is_empty() {
  [ -z "$(find "$ES_DATA_DIR" -mindepth 1 -maxdepth 1 ! -name lost+found ! -name .elk-airgap-copying -print -quit 2>/dev/null)" ]
}
# Has Elasticsearch ever started on this server? (It writes its log then.)
started_before() { find /var/log/elasticsearch -maxdepth 1 -name '*.log' -size +0 2>/dev/null | grep -q .; }
FINISHED_MARK=/etc/elasticsearch/.elk-airgap-cluster-finished   # written by finish-cluster.sh

step "Elasticsearch $ES_VERSION on $NODE_NAME ($NODE_IP)$([ $first = yes ] && echo ', the FIRST node')"

# ---------------------------------------------------------------------------------------------
step "1. Package"
have=$(installed_version elasticsearch)
GENERATED_PW=''
if [ -n "$have" ] && [ "$have" != "$ES_VERSION" ]; then
  die "Elasticsearch $have is installed and env.sh says $ES_VERSION. To change versions, use upgrade.sh."
elif [ -n "$have" ]; then
  pass "Elasticsearch $have is already installed"
else
  verify_package elasticsearch
  stop_if_failed
  log=$LOG_DIR/elasticsearch-rpm-install-$(date +%Y%m%d-%H%M%S).log
  install -m 600 /dev/null "$log"
  rpm --install "$(pkg_file elasticsearch)" 2>&1 | tee -a "$log"
  [ "${PIPESTATUS[0]}" -eq 0 ] || die "rpm --install failed. Output is in $log"
  pass "Installed $(basename "$(pkg_file elasticsearch)")"
  # The RPM prints an elastic password once. On node 1 it becomes the cluster's password: keep it
  # in memory. On nodes 2 and 3 it is thrown away by the enrollment. Remove it from the log file.
  if [ "$first" = yes ]; then
    GENERATED_PW=$(sed -n 's/.*built-in superuser is : *//p' "$log" | head -n1 | tr -d '[:space:]')
  else
    echo "  (Ignore the password above: this node will use the cluster's elastic password after it joins.)"
  fi
  sed -i 's/\(built-in superuser is : *\).*/\1<removed by elk-airgap>/' "$log"
  info "Install output saved to $log (password removed)"
fi

# ---------------------------------------------------------------------------------------------
step "2. Folders"
if [ ! -d "$ES_DATA_DIR" ]; then
  [ -d "$(dirname "$ES_DATA_DIR")" ] || die "$(dirname "$ES_DATA_DIR") does not exist. Mount the data disk first."
  install -d -o elasticsearch -g elasticsearch -m 750 "$ES_DATA_DIR" && pass "Created $ES_DATA_DIR"
fi
if [ "$ES_DATA_DIR" != /var/lib/elasticsearch ]; then
  chown elasticsearch:elasticsearch "$ES_DATA_DIR" && chmod 750 "$ES_DATA_DIR"
fi
mnt=$(findmnt -no TARGET --target "$ES_DATA_DIR")
pass "Data folder $ES_DATA_DIR, owner $(stat -c %U:%G "$ES_DATA_DIR"), on the disk mounted at $mnt ($(gb_free "$ES_DATA_DIR") GB free)"
if [ "$mnt" = / ] && [ "$ES_DATA_DIR" != /var/lib/elasticsearch ]; then
  warn "$ES_DATA_DIR is on the system disk (/). If it should be on a data disk, mount that disk first."
fi

# This node's data in another folder? (ES_DATA_DIR changed in env.sh, or a move that stopped half-way)
MOVE_FROM=''
if [ -n "$have" ] && data_is_empty; then
  cur=$(yml_active "$YML" path.data | tail -n1 | sed 's/^path\.data: *//; s/^"//; s/"$//')
  for d in "$cur" /var/lib/elasticsearch; do
    if [ -n "$d" ] && [ "$d" != "$ES_DATA_DIR" ] && [ -d "$d" ] && ! dir_is_empty "$d"; then MOVE_FROM=$d; break; fi
  done
fi
if [ -n "$MOVE_FROM" ]; then
  need_mb=$(du -sm "$MOVE_FROM" | cut -f1)
  free_mb=$(df -Pm "$ES_DATA_DIR" | awk 'NR == 2 {print $4}')
  info "This node's data is in $MOVE_FROM (${need_mb} MB); env.sh says $ES_DATA_DIR: the data moves there"
  [ "$free_mb" -gt $((need_mb + need_mb / 10 + 100)) ] || die "Not enough space in $ES_DATA_DIR: ${free_mb} MB free, about $((need_mb + need_mb / 10 + 100)) MB needed."
  systemctl is-active -q elasticsearch ||
    die "Elasticsearch is not running here. Start it on its current data (systemctl start elasticsearch), then run this again."
  ES_BASE=https://$NODE_IP:9200
  need_elastic_password
  es_req GET /_cluster/health
  [ "$(json_get status <<<"$ES_BODY")" = green ] || die "The cluster is not green. Move the data on a green cluster only, one node at a time."
  confirm "  Move it now? Elasticsearch on $NODE_NAME stops during the copy; the other nodes keep the cluster running." ||
    die "Nothing changed. To keep the data where it is, set ES_DATA_DIR=$MOVE_FROM in env.sh."
elif [ -n "$have" ] && started_before && data_is_empty; then
  die "$ES_DATA_DIR is empty, but Elasticsearch has run on this node before, so its data is in another folder.
  Starting it on an empty folder would cut it off from its data. Set ES_DATA_DIR in env.sh to the folder that
  holds the data (path.data in $YML shows it), then run this again: it moves the data for you."
fi
if tmp_is_noexec; then
  install -d -o elasticsearch -g elasticsearch -m 750 /var/lib/elasticsearch-tmp
  if grep -q '^ES_TMPDIR=' "$SYSCONFIG"; then
    sed -i 's|^ES_TMPDIR=.*|ES_TMPDIR=/var/lib/elasticsearch-tmp|' "$SYSCONFIG"
  else
    printf '\n# /tmp is noexec on this VM (set by elk-airgap)\nES_TMPDIR=/var/lib/elasticsearch-tmp\n' >>"$SYSCONFIG"
  fi
  pass "/tmp is noexec: Java temp folder set to /var/lib/elasticsearch-tmp in $SYSCONFIG"
fi
if [ -n "$ES_SNAPSHOT_DIR" ]; then
  testfile="$ES_SNAPSHOT_DIR/.elk-airgap-write-test-$NODE_NAME"
  if runuser -u elasticsearch -- touch "$testfile" 2>/dev/null; then
    rm -f "$testfile"
    pass "Snapshot folder $ES_SNAPSHOT_DIR is writable by elasticsearch (uid $(id -u elasticsearch))"
  else
    fail "Elasticsearch cannot write to $ES_SNAPSHOT_DIR. On NFS, the elasticsearch user needs the same uid on all 3 nodes (here: $(id -u elasticsearch))."
  fi
fi

# ---------------------------------------------------------------------------------------------
step "3. Join the cluster (enrollment)"
if [ "$first" = yes ]; then
  pass "Not needed: this node starts the cluster"
else
  if [ -f "$ENROLLED_MARK" ]; then
    pass "Already enrolled on $(cat "$ENROLLED_MARK")"
  else
    data_is_empty || die "$ES_DATA_DIR is not empty: this node has started before, so it cannot be enrolled. See 'Start over on one VM' in the runbook."
    if [ -z "$TOKEN" ]; then
      echo "  On ${ES_NAMES[0]} run:  ./node-token.sh   (it prints a token)"
      read -r -s -p "  Paste the token here (it is valid for 30 minutes): " TOKEN </dev/tty
      echo
    fi
    TOKEN=$(tr -d '[:space:]' <<<"$TOKEN")
    # The token is base64 JSON: {"ver":..., "adr":["ip:9200",...], "fgr":..., "key":...}
    decoded=$("$PY" -c 'import base64, sys; t = sys.argv[1]; print(base64.b64decode(t + "=" * (-len(t) % 4)).decode())' "$TOKEN" 2>/dev/null)
    adr=$(json_get adr <<<"$decoded" | tr -d '[]" ' | tr ',' ' ')
    tver=$(json_get ver <<<"$decoded")
    [ -n "$adr" ] || die "That is not a node enrollment token. Create one on ${ES_NAMES[0]} with: $ES_BIN/elasticsearch-create-enrollment-token -s node"
    info "Token made by Elasticsearch $tver, points to: $adr"
    reach=no
    for a in $adr; do
      r=$(tcp_probe "${a%:*}" "${a##*:}" 3)
      if [ "$r" = open ]; then pass "$a is reachable"; reach=yes; else warn "$a: $r"; fi
    done
    [ "$reach" = yes ] || die "No address in the token is reachable from here. Run ./check-network.sh, then try again."
    echo "  Next, elasticsearch-reconfigure-node asks whether to continue: answer y."
    "$ES_BIN/elasticsearch-reconfigure-node" --enrollment-token "$TOKEN" || die "Enrollment failed (see the message above). Tokens expire after 30 minutes: create a new one and run this script again."
    date '+%Y-%m-%d %H:%M:%S' >"$ENROLLED_MARK"
    pass "Enrolled: this node now has the cluster's certificates"
  fi
fi

# ---------------------------------------------------------------------------------------------
step "4. Settings in $YML"
before=$(md5sum <"$YML")
# The cluster has formed once finish-cluster.sh ran (marker), or, for clusters set up before the
# marker existed, once the node has run and cluster.initial_master_nodes is gone from the file.
finished=no
if [ -f "$FINISHED_MARK" ] || { started_before && ! yml_active "$YML" cluster.initial_master_nodes >/dev/null; }; then
  finished=yes
fi
seeds=''
for ip in "${ES_IPS[@]}"; do seeds+="\"$ip:9300\", "; done
yml_set "$YML" cluster.name "$CLUSTER_NAME"
yml_set "$YML" node.name "$NODE_NAME"
yml_set "$YML" path.data "$ES_DATA_DIR"
yml_set "$YML" transport.host "$NODE_IP"            # one fixed IP: the nodes find each other on it
yml_set "$YML" http.host 0.0.0.0                    # clients may use any interface, including localhost
yml_set "$YML" http.publish_host "$NODE_IP"
yml_set "$YML" discovery.seed_hosts "[${seeds%, }]"
if [ "$first" = yes ] && [ "$finished" = no ]; then
  # Only until the cluster has formed (Elasticsearch ignores it after that). finish-cluster.sh removes it.
  yml_set "$YML" cluster.initial_master_nodes "[\"$NODE_NAME\"]"
else
  yml_set "$YML" cluster.initial_master_nodes "" unset
fi
yml_set "$YML" ingest.geoip.downloader.enabled false   # air gap: do not try to download GeoIP databases
if [ -n "$ES_SNAPSHOT_DIR" ]; then
  yml_set "$YML" path.repo "[\"$ES_SNAPSHOT_DIR\"]"
else
  yml_set "$YML" path.repo "" unset
fi
yml_block "$YML" | sed 's/^/    /'
changed=no
[ "$(md5sum <"$YML")" != "$before" ] && changed=yes
for k in xpack.security.enabled xpack.security.http.ssl xpack.security.transport.ssl; do
  # "key:" (the RPM's block) or "key.something:" (written by use-own-cert.sh)
  grep -qE "^${k//./\\.}[.:]" "$YML" || fail "$k is missing from $YML: the security auto-configuration did not run"
done
stop_if_failed

# ---------------------------------------------------------------------------------------------
step "5. Start"
systemctl daemon-reload
systemctl enable -q elasticsearch.service
if [ -n "$MOVE_FROM" ]; then
  # Like one step of a rolling restart: replicas stay put while this node is away
  es_req PUT /_cluster/settings -H 'Content-Type: application/json' \
    -d '{"persistent":{"cluster.routing.allocation.enable":"primaries"}}' || die "Could not pause allocation (HTTP $ES_CODE): $ES_BODY"
  pass "Replica allocation paused"
  es_req POST /_flush || true
  systemctl stop elasticsearch || die "Could not stop Elasticsearch"
  pass "Elasticsearch stopped"
  tmp=$ES_DATA_DIR/.elk-airgap-copying          # files appear in the data folder only once the copy is complete
  rm -rf "$tmp"
  echo "  Copying $MOVE_FROM -> $ES_DATA_DIR ..."
  if ! cp -a "$MOVE_FROM/." "$tmp/"; then
    rm -rf "$tmp"
    die "The copy failed (disk full?). The data is untouched in $MOVE_FROM. Fix the cause and run this again;
  or set ES_DATA_DIR back to $MOVE_FROM, run this again, and the node starts on its old folder."
  fi
  find "$tmp" -mindepth 1 -maxdepth 1 -exec mv -t "$ES_DATA_DIR" {} +
  rmdir "$tmp"
  n_old=$(find "$MOVE_FROM" -type f | wc -l)
  n_new=$(find "$ES_DATA_DIR" -type f | wc -l)
  [ "$n_old" -eq "$n_new" ] || die "File counts differ: $n_old in $MOVE_FROM, $n_new in $ES_DATA_DIR. Nothing deleted; look before starting."
  chown -R elasticsearch:elasticsearch "$ES_DATA_DIR"
  pass "Copied: $n_new files, $(du -sm "$ES_DATA_DIR" | cut -f1) MB"
  systemctl start elasticsearch ||
    die "Elasticsearch did not start on $ES_DATA_DIR: tail -n 100 /var/log/elasticsearch/$CLUSTER_NAME.log. The old copy is untouched in $MOVE_FROM."
  pass "Started on $ES_DATA_DIR"
  back() { es_req GET "/_cat/nodes?h=name" && grep -qx "$NODE_NAME" <<<"$ES_BODY"; }
  wait_for 300 "$NODE_NAME to be back in the cluster" back || die "$NODE_NAME is not back: look in /var/log/elasticsearch/$CLUSTER_NAME.log"
  es_req PUT /_cluster/settings -H 'Content-Type: application/json' \
    -d '{"persistent":{"cluster.routing.allocation.enable":null}}' || die "Could not turn allocation back on (HTTP $ES_CODE): $ES_BODY"
  pass "Allocation back on"
  green() { es_req GET /_cluster/health && [ "$(json_get status <<<"$ES_BODY")" = green ]; }
  if wait_for 1800 "the cluster to be green" green; then
    pass "Cluster is green"
    if confirm "  Delete the old copy in $MOVE_FROM? The node runs on $ES_DATA_DIR now."; then
      find "$MOVE_FROM" -mindepth 1 -delete && pass "Old copy deleted"
    else
      info "Old copy kept in $MOVE_FROM. Delete it later with: find $MOVE_FROM -mindepth 1 -delete"
    fi
  else
    warn "Not green yet: wait for green (./check.sh cluster) before the next node. The old copy stays in $MOVE_FROM."
  fi
elif systemctl is-active -q elasticsearch; then
  if [ "$changed" = yes ]; then
    if confirm "  Settings changed. Restart Elasticsearch on $NODE_NAME now?"; then
      systemctl restart elasticsearch || die "Restart failed: journalctl -u elasticsearch; tail -n 100 /var/log/elasticsearch/$CLUSTER_NAME.log"
      pass "Restarted"
    else
      warn "Not restarted: the new settings apply at the next restart"
    fi
  else
    pass "Already running, settings unchanged"
  fi
else
  echo "  Starting (systemctl waits until the node is ready; the first start can take a minute) ..."
  if ! systemctl start elasticsearch; then
    echo "---- last lines of /var/log/elasticsearch/$CLUSTER_NAME.log ----"
    tail -n 40 "/var/log/elasticsearch/$CLUSTER_NAME.log" 2>/dev/null
    die "Elasticsearch did not start. More: journalctl -u elasticsearch -n 50"
  fi
  pass "Started"
fi

# ---------------------------------------------------------------------------------------------
step "6. Check"
ELASTIC_PASSWORD=${ELASTIC_PASSWORD:-$GENERATED_PW}
if [ "$first" = yes ]; then
  ES_BASE=https://$NODE_IP:9200
  need_elastic_password
else
  # Check the password on node 1, which is surely in the cluster. This node accepts logins
  # only once it has joined, because the users live in the cluster's security index.
  ES_BASE=https://${ES_IPS[0]}:9200
  need_elastic_password
  ES_BASE=https://$NODE_IP:9200
  accepts_login() { es_req GET /_security/_authenticate; }
  wait_for 180 "$NODE_NAME to join and accept logins" accepts_login ||
    die "$NODE_NAME does not accept logins: it has not joined. Look in /var/log/elasticsearch/$CLUSTER_NAME.log"
fi
es_req GET /
name=$(json_get cluster_name <<<"$ES_BODY")
ver=$(json_get version.number <<<"$ES_BODY")
if [ "$name" = "$CLUSTER_NAME" ]; then pass "Cluster name: $name"; else fail "Cluster name is '$name', env.sh says $CLUSTER_NAME"; fi
if [ "$ver" = "$ES_VERSION" ]; then pass "Version: $ver"; else fail "Version is $ver, env.sh says $ES_VERSION"; fi
in_cluster() { es_req GET "/_cat/nodes?h=name" && grep -qx "$NODE_NAME" <<<"$ES_BODY"; }
if wait_for 120 "$NODE_NAME to be in the cluster" in_cluster; then
  es_req GET "/_cat/nodes?v&h=name,ip,version,node.role,master&s=name"
  pass "Nodes in the cluster now:"
  sed 's/^/      /' <<<"$ES_BODY"
else
  fail "$NODE_NAME is not in the cluster. Look in /var/log/elasticsearch/$CLUSTER_NAME.log"
fi
if command -v openssl >/dev/null; then
  if tls_verify "$NODE_IP" 9200 "$ES_CA_FILE"; then
    pass "The HTTP certificate is valid for $NODE_IP (Kibana and Logstash will accept it)"
  else
    fail "The HTTP certificate does not match $NODE_IP: $TLS_RESULT"
  fi
fi
install -D -m 644 "$ES_CA_SYSTEM" "$CERTS_DIR/http_ca.crt"
pass "Cluster CA copied to $CERTS_DIR/http_ca.crt for Kibana and Logstash (SHA-256 $(ca_fingerprint "$ES_CA_SYSTEM"))"

summary
rc=$?
if [ -n "$GENERATED_PW" ]; then
  printf '\n%s  Password of the elastic user: %s%s\n' "$C_B" "$GENERATED_PW" "$C_0"
  echo "  Put it in your password vault now. It is not stored anywhere on this VM."
  echo "  (Lost it? $ES_BIN/elasticsearch-reset-password -u elastic -i sets a new one.)"
fi
if [ $rc -eq 0 ]; then
  echo
  printf 'Cluster CA fingerprint (Kibana and Logstash ask you to compare it):\n  %s%s%s\n\n' "$C_B" "$(ca_fingerprint "$ES_CA_SYSTEM")" "$C_0"
  if [ "$first" = yes ]; then
    echo "Next: ./node-token.sh here, then ./install-elasticsearch.sh on the next node (paste the token there)."
  else
    echo "Next: the next node, or, when all ${#ES_IPS[@]} nodes are in, ./finish-cluster.sh on ${ES_NAMES[0]} (Step 7)."
  fi
fi
exit $rc
