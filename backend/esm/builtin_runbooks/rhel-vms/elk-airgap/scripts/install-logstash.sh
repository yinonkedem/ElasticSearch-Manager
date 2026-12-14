#!/usr/bin/env bash
# install-logstash.sh - install Logstash, give it its own Elasticsearch user, write the pipeline, start it.
# Run on the Logstash VM, as root.
#
#   ./install-logstash.sh                     first install, or re-apply the settings
#   ./install-logstash.sh --force-pipeline    also overwrite /etc/logstash/conf.d/main.conf from the template
#   ./install-logstash.sh --rotate-password   also give logstash_internal a new password
#
# Needs certs/http_ca.crt in the bundle (copied from es node 1) and the elastic password.
# What it sets up:
#   - role logstash_writer and user logstash_internal in Elasticsearch (password random, never shown)
#   - that password in the Logstash keystore, which is itself protected by a password kept in
#     /etc/sysconfig/logstash (root only), as Elastic recommends
#   - logstash.yml: disk queue (LS_QUEUE_MAX_BYTES), monitoring API on 127.0.0.1 only
#   - the pipeline from config/logstash-main.conf: Beats in, Elasticsearch out over verified TLS
set -uo pipefail
. "$(dirname "$0")/lib.sh"
need_root
load_env
require_role logstash

force_pipeline=no rotate=no
for a in "$@"; do
  case $a in
    --force-pipeline) force_pipeline=yes ;;
    --rotate-password) rotate=yes ;;
    *) die "Unknown argument: $a" ;;
  esac
done

LS_HOME=/usr/share/logstash
YML=/etc/logstash/logstash.yml
JVM=/etc/logstash/jvm.options
SYSCONFIG=/etc/sysconfig/logstash
KS=/etc/logstash/logstash.keystore
CA=/etc/logstash/certs/http_ca.crt
PIPE=/etc/logstash/conf.d/main.conf
TEMPLATE=$BUNDLE_DIR/config/logstash-main.conf
LS_USER=logstash_internal
install -d -m 700 "$LOG_DIR"

step "Logstash $LOGSTASH_VERSION on $NODE_NAME ($NODE_IP)"

# ---------------------------------------------------------------------------------------------
step "1. Package"
have=$(installed_version logstash)
if [ -n "$have" ] && [ "$have" != "$LOGSTASH_VERSION" ]; then
  die "Logstash $have is installed and env.sh says $LOGSTASH_VERSION. To change versions, use upgrade.sh."
elif [ -n "$have" ]; then
  pass "Logstash $have is already installed"
else
  verify_package logstash
  stop_if_failed
  rpm --install "$(pkg_file logstash)" || die "rpm --install failed"
  pass "Installed $(basename "$(pkg_file logstash)")"
fi

# ---------------------------------------------------------------------------------------------
step "2. Trust and reach Elasticsearch"
install_ca "$CA" logstash
command -v openssl >/dev/null || die "openssl is needed for the TLS check"
for ip in "${ES_IPS[@]}"; do
  if tls_verify "$ip" 9200 "$CA"; then pass "TLS to $ip:9200 verified"
  else fail "TLS to $ip:9200: ${TLS_RESULT:-no answer} (right CA? port open? run ./check-network.sh)"; fi
done
stop_if_failed
ES_CA_FILE=$CA
need_elastic_password
pass "Logged in to Elasticsearch at $ES_BASE as elastic"

# ---------------------------------------------------------------------------------------------
step "3. Logstash's own user in Elasticsearch"
# Privileges from Elastic's "Secure your connection to Elasticsearch", for the index names
# Logstash may write to (the same patterns ECK gives its Logstash user).
role_json='{
  "cluster": ["manage_index_templates", "monitor", "manage_ilm"],
  "indices": [{
    "names": ["logs-*", "logstash-*", "ecs-logstash-*"],
    "privileges": ["write", "create", "create_index", "manage", "manage_ilm"]
  }]
}'
if es_req PUT /_security/role/logstash_writer -H 'Content-Type: application/json' -d "$role_json"; then
  pass "Role logstash_writer is in place (logs-*, logstash-*, ecs-logstash-*)"
else
  die "Cannot create role logstash_writer (HTTP $ES_CODE): $ES_BODY"
fi

# The keystore is protected by a password that systemd hands to Logstash from /etc/sysconfig/logstash
touch "$SYSCONFIG" && chown root:root "$SYSCONFIG" && chmod 600 "$SYSCONFIG"
LOGSTASH_KEYSTORE_PASS=$(sed -n 's/^LOGSTASH_KEYSTORE_PASS=//p' "$SYSCONFIG" | tail -n1)
if [ -z "$LOGSTASH_KEYSTORE_PASS" ]; then
  [ -f "$KS" ] && die "$KS exists but $SYSCONFIG has no LOGSTASH_KEYSTORE_PASS. Move the old keystore away and run again."
  LOGSTASH_KEYSTORE_PASS=$(random_secret 40)
  printf '# Password of the Logstash keystore (set by elk-airgap install-logstash.sh)\nLOGSTASH_KEYSTORE_PASS=%s\n' "$LOGSTASH_KEYSTORE_PASS" >>"$SYSCONFIG"
  pass "Keystore password created in $SYSCONFIG (root only)"
fi
export LOGSTASH_KEYSTORE_PASS
ks() { "$LS_HOME/bin/logstash-keystore" --path.settings /etc/logstash "$@"; }
ks_has() { ks list 2>/dev/null | grep -qix "$1"; }   # the Logstash keystore stores key names in lowercase
before_ks=$([ -f "$KS" ] && md5sum <"$KS")
if [ ! -f "$KS" ]; then
  ks create >/dev/null 2>&1 || die "logstash-keystore create failed"
  pass "Keystore $KS created"
fi

user_exists=no
es_req GET "/_security/user/$LS_USER" && user_exists=yes
if [ "$user_exists" = yes ] && ks_has LS_ES_PWD && [ "$rotate" = no ]; then
  pass "User $LS_USER and its password in the keystore: kept (--rotate-password makes a new one)"
else
  pw=$(random_secret 32)
  printf '{"password":"%s","roles":["logstash_writer"],"full_name":"Logstash on %s"}' "$pw" "$LOGSTASH_NAME" |
    es_req PUT "/_security/user/$LS_USER" -H 'Content-Type: application/json' --data-binary @- ||
    die "Cannot create user $LS_USER (HTTP $ES_CODE): $ES_BODY"
  if ks_has LS_ES_PWD; then ks remove LS_ES_PWD >/dev/null 2>&1; fi
  printf '%s\n' "$pw" | ks add LS_ES_PWD >/dev/null 2>&1
  unset pw
  ks_has LS_ES_PWD || die "Could not add LS_ES_PWD to the keystore. Add it by hand: $LS_HOME/bin/logstash-keystore --path.settings /etc/logstash add LS_ES_PWD"
  pass "User $LS_USER created; its password is only in the keystore, as LS_ES_PWD"
fi
chown logstash:root "$KS" && chmod 600 "$KS"
ks_changed=no
[ "$(md5sum <"$KS")" != "$before_ks" ] && ks_changed=yes

# ---------------------------------------------------------------------------------------------
step "4. Settings"
before=$(cat "$YML" "$JVM" "$PIPE" 2>/dev/null | md5sum)
yml_set "$YML" node.name "\"$LOGSTASH_NAME\""
yml_set "$YML" api.http.host 127.0.0.1          # monitoring API: this VM only
yml_set "$YML" queue.type persisted             # events wait on disk while Elasticsearch is unreachable
yml_set "$YML" queue.max_bytes "$LS_QUEUE_MAX_BYTES"
yml_block "$YML" | sed 's/^/    /'

if ! grep -qx -- "-Xms$LS_HEAP" "$JVM" || ! grep -qx -- "-Xmx$LS_HEAP" "$JVM"; then
  backup_once "$JVM"
  sed -i -E "s/^-Xms[0-9]+[kKmMgG]?\$/-Xms$LS_HEAP/; s/^-Xmx[0-9]+[kKmMgG]?\$/-Xmx$LS_HEAP/" "$JVM"
fi
if grep -qx -- "-Xms$LS_HEAP" "$JVM" && grep -qx -- "-Xmx$LS_HEAP" "$JVM"; then pass "Heap $LS_HEAP in $JVM"
else fail "Could not set the heap in $JVM (look for the -Xms/-Xmx lines)"; fi
if tmp_is_noexec; then
  install -d -o logstash -g logstash -m 750 /var/lib/logstash/tmp
  if ! grep -qx -- '-Djava.io.tmpdir=/var/lib/logstash/tmp' "$JVM"; then
    backup_once "$JVM"
    printf '\n# /tmp is noexec on this VM (set by elk-airgap)\n-Djava.io.tmpdir=/var/lib/logstash/tmp\n' >>"$JVM"
  fi
  pass "/tmp is noexec: Java temp folder set to /var/lib/logstash/tmp"
fi

if [ ! -f "$PIPE" ] || [ "$force_pipeline" = yes ]; then
  [ -f "$PIPE" ] && cp -p "$PIPE" "$PIPE.bak-elk-airgap-$(date +%Y%m%d-%H%M%S)"
  [ -f "$TEMPLATE" ] || die "Template $TEMPLATE not found"
  hosts=$(es_https_hosts_json | sed 's/,/, /g')
  sed -e "s|@ES_HOSTS@|$hosts|" -e "s|@CA@|$CA|" -e "s|@LS_USER@|$LS_USER|" \
    -e "s|@BEATS_PORT@|$LS_BEATS_PORT|" -e "s|@TEST_PORT@|$LS_TEST_PORT|" "$TEMPLATE" >"$PIPE"
  chown root:logstash "$PIPE" && chmod 640 "$PIPE"
  pass "Pipeline written: $PIPE"
else
  pass "Pipeline $PIPE exists: kept (--force-pipeline rewrites it from the template)"
fi
others=$(find /etc/logstash/conf.d -maxdepth 1 -name '*.conf' ! -name main.conf -printf '%f ')
[ -z "$others" ] || warn "Other files in /etc/logstash/conf.d join the same pipeline: $others"
changed=$ks_changed
[ "$(cat "$YML" "$JVM" "$PIPE" 2>/dev/null | md5sum)" != "$before" ] && changed=yes

# ---------------------------------------------------------------------------------------------
step "5. Test the configuration (as user logstash, about a minute)"
tmpdata=$(mktemp -d /var/lib/logstash/configtest.XXXXXX)
chown logstash:logstash "$tmpdata"
testlog=$LOG_DIR/logstash-configtest-$(date +%Y%m%d-%H%M%S).log
runuser -u logstash -- "$LS_HOME/bin/logstash" --path.settings /etc/logstash --path.data "$tmpdata" \
  --path.config '/etc/logstash/conf.d/*.conf' --config.test_and_exit >"$testlog" 2>&1
rc=$?
rm -rf "$tmpdata"
if [ $rc -eq 0 ] && grep -q 'Configuration OK' "$testlog"; then
  pass "Configuration OK"
else
  grep -iE 'error|exception|cannot' "$testlog" | tail -n 15 | cut -c1-300
  die "The configuration test failed. Full output: $testlog"
fi

# ---------------------------------------------------------------------------------------------
step "6. Start"
systemctl daemon-reload
systemctl enable -q logstash.service
if systemctl is-active -q logstash; then
  if [ "$changed" = yes ]; then systemctl restart logstash && pass "Restarted (settings changed)"
  else pass "Already running, settings unchanged"; fi
else
  systemctl start logstash && pass "Started"
fi
main_running() { curl -s --max-time 5 http://127.0.0.1:9600/_node/pipelines/main | grep -q '"main"'; }
if ! wait_for 180 "pipeline main to run" main_running; then
  tail -n 20 /var/log/logstash/logstash-plain.log 2>/dev/null | cut -c1-300
  die "Logstash did not start the pipeline. More: journalctl -u logstash -n 50"
fi
pass "Pipeline main is running"

summary || exit 1
echo
echo "Running the Logstash checks, with a test event through to Elasticsearch:"
export ELASTIC_PASSWORD   # so check.sh does not ask again
exec bash "$(dirname "$0")/check.sh"
