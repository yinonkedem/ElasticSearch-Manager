#!/usr/bin/env bash
# install-kibana.sh - install Kibana, connect it to every Elasticsearch node, start it. Run on the Kibana VM, as root.
#
#   ./install-kibana.sh
#
# Needs certs/http_ca.crt in the bundle (copied from es node 1) and the elastic password.
# Elastic's tutorial enrolls Kibana in the browser with a token. This script reaches the same result
# without the browser, and with one difference: kibana.yml lists ALL Elasticsearch nodes, so Kibana keeps
# working when one node is down (browser enrollment writes only the node that made the token).
#   - a service account token for Kibana is created in Elasticsearch and kept in the Kibana keystore
#   - the three encryption keys are created once and kept in the Kibana keystore
# Safe to run again: keys are kept, the token is kept if it still exists, settings are re-applied.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
need_root
load_env
require_role kibana

YML=/etc/kibana/kibana.yml
KS_BIN=/usr/share/kibana/bin/kibana-keystore
KS_FILE=/etc/kibana/kibana.keystore
CA=/etc/kibana/certs/http_ca.crt
TOKEN_NAME="${KIBANA_NAME//[^A-Za-z0-9_-]/-}-token"
export KBN_PATH_CONF=/etc/kibana

step "Kibana $KIBANA_VERSION on $NODE_NAME ($NODE_IP)"

# ---------------------------------------------------------------------------------------------
step "1. Package"
have=$(installed_version kibana)
if [ -n "$have" ] && [ "$have" != "$KIBANA_VERSION" ]; then
  die "Kibana $have is installed and env.sh says $KIBANA_VERSION. To change versions, use upgrade.sh."
elif [ -n "$have" ]; then
  pass "Kibana $have is already installed"
else
  verify_package kibana
  stop_if_failed
  rpm --install "$(pkg_file kibana)" || die "rpm --install failed"
  pass "Installed $(basename "$(pkg_file kibana)")"
fi

# ---------------------------------------------------------------------------------------------
step "2. Trust and reach Elasticsearch"
install_ca "$CA" kibana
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
step "3. Kibana keystore ($KS_FILE)"
before_ks=$([ -f "$KS_FILE" ] && md5sum <"$KS_FILE")
[ -f "$KS_FILE" ] || "$KS_BIN" create >/dev/null || die "kibana-keystore create failed"
ks_has() { "$KS_BIN" list 2>/dev/null | grep -qx "$1"; }
ks_put() {  # ks_put KEY VALUE (replaces an existing value)
  if ks_has "$1"; then "$KS_BIN" remove "$1" >/dev/null || return 1; fi
  printf '%s' "$2" | "$KS_BIN" add "$1" --stdin >/dev/null
}
for k in xpack.encryptedSavedObjects.encryptionKey xpack.reporting.encryptionKey xpack.security.encryptionKey; do
  if ks_has "$k"; then
    pass "$k: kept (never change it once Kibana holds data)"
  else
    ks_put "$k" "$(random_secret 48)" && pass "$k: created" || fail "$k: could not add it"
  fi
done

cred_path=/_security/service/elastic/kibana/credential/token/$TOKEN_NAME
es_req GET /_security/service/elastic/kibana/credential || die "Cannot list Kibana's service tokens (HTTP $ES_CODE): $ES_BODY"
token_in_es=no
[ -n "$(json_get "tokens.$TOKEN_NAME" <<<"$ES_BODY")" ] && token_in_es=yes
if [ "$token_in_es" = yes ] && ks_has elasticsearch.serviceAccountToken; then
  pass "Service token $TOKEN_NAME: kept"
else
  [ "$token_in_es" = yes ] && es_req DELETE "$cred_path"
  es_req POST "$cred_path" || die "Cannot create the service token (HTTP $ES_CODE): $ES_BODY"
  value=$(json_get token.value <<<"$ES_BODY")
  [ -n "$value" ] || die "Elasticsearch returned no token value: $ES_BODY"
  ks_put elasticsearch.serviceAccountToken "$value" && pass "Service token $TOKEN_NAME: created and stored" || die "Could not store the token"
  unset value
fi
chown root:kibana "$KS_FILE" && chmod 660 "$KS_FILE"
ks_changed=no
[ "$(md5sum <"$KS_FILE")" != "$before_ks" ] && ks_changed=yes

# ---------------------------------------------------------------------------------------------
step "4. Settings in $YML"
before=$(md5sum <"$YML")
yml_set "$YML" server.port 5601
yml_set "$YML" server.host '"0.0.0.0"'
yml_set "$YML" server.name "\"$KIBANA_NAME\""
yml_set "$YML" server.publicBaseUrl "\"${KIBANA_PUBLIC_URL%/}\""
yml_set "$YML" elasticsearch.hosts "$(es_https_hosts_json)"
yml_set "$YML" elasticsearch.ssl.certificateAuthorities "[\"$CA\"]"
yml_set "$YML" elasticsearch.username "" unset        # the service token replaces user and password
yml_set "$YML" elasticsearch.password "" unset
yml_set "$YML" elasticsearch.serviceAccountToken "" unset   # it lives in the keystore
yml_set "$YML" telemetry.optIn false                  # air gap: nothing is sent to Elastic
yml_set "$YML" telemetry.allowChangingOptInStatus false
yml_set "$YML" newsfeed.enabled false
yml_set "$YML" xpack.fleet.isAirGapped true
yml_set "$YML" monitoring.ui.ccs.enabled false        # no cross-cluster search in Stack Monitoring (no remote clusters)
yml_block "$YML" | sed 's/^/    /'
changed=$ks_changed
[ "$(md5sum <"$YML")" != "$before" ] && changed=yes

# ---------------------------------------------------------------------------------------------
step "5. Start"
systemctl daemon-reload
systemctl enable -q kibana.service
if systemctl is-active -q kibana; then
  if [ "$changed" = yes ]; then systemctl restart kibana && pass "Restarted (settings changed)"
  else pass "Already running, settings unchanged"; fi
else
  systemctl start kibana && pass "Started"
fi
kibana_available() {
  curl -s --max-time 10 -K <(_curl_auth) http://127.0.0.1:5601/api/status | json_get status.overall.level | grep -qx available
}
if ! wait_for 300 "Kibana to be available (the first start takes 1-3 minutes)" kibana_available; then
  echo "---- last lines of /var/log/kibana/kibana.log ----"
  tail -n 15 /var/log/kibana/kibana.log 2>/dev/null | cut -c1-400
  die "Kibana is not available. More: journalctl -u kibana -n 50"
fi
pass "Kibana is available"

summary || exit 1
echo
echo "Open $KIBANA_PUBLIC_URL and log in as elastic. Running the Kibana checks:"
export ELASTIC_PASSWORD   # so check.sh does not ask again
exec bash "$(dirname "$0")/check.sh"
