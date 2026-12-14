#!/usr/bin/env bash
# cluster-state-encryption.sh - 9.5 and later: the password that protects each node's copy of the cluster
# state encryption key. A cluster created before 9.5 has none after the upgrade: it stays healthy, but
# features that keep secrets in the cluster state cannot store them (HTTP 503) until every node has one.
#
# Usage: ./cluster-state-encryption.sh add|reload|check
#   add      on EVERY Elasticsearch node, as root, after the last node runs 9.5:
#            puts a random password (id v1) and the active id in this node's keystore. No restart.
#   reload   ONCE, on any node, after "add" ran on every node: one reload of the secure settings,
#            for all nodes at the same time (Elastic: never node by node), then "check"
#   check    the cluster_state_encryption health indicator of every node (read-only)
#
# The password is node-local (each node may have its own) and stays only in that node's keystore.
# Never run "add" on a node that still runs 9.3: it would not start with a setting it does not know.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
load_env
KS=/usr/share/elasticsearch/bin/elasticsearch-keystore
KS_FILE=/etc/elasticsearch/elasticsearch.keystore
PW_ID=v1
PW_SETTING=cluster.state.encryption.password.$PW_ID
ID_SETTING=cluster.state.encryption.active_password_id

ks_has() { "$KS" list 2>/dev/null | grep -qx "$1"; }
fix_keystore_owner() { chown root:elasticsearch "$KS_FILE" && chmod 660 "$KS_FILE"; }

do_add() {
  need_root
  local have
  have=$(installed_version elasticsearch)
  [ -n "$have" ] || die "Elasticsearch is not installed on this server."
  ver_ge "$have" 9.5.0 || die "This node runs $have. Cluster state encryption exists from 9.5: upgrade the node first."
  [ -f "$KS_FILE" ] || die "$KS_FILE not found"
  step "Keystore of $(hostname) ($KS_FILE)"
  if "$KS" has-passwd >/dev/null 2>&1; then
    info "This keystore has a password. The keystore tool asks for it, then for the value:"
    if ! ks_has "$PW_SETTING"; then
      echo "  For $PW_SETTING type a long random password (it stays in this keystore only)."
      "$KS" add "$PW_SETTING" || die "Could not add $PW_SETTING"
    fi
    echo "  For $ID_SETTING type: $PW_ID"
    "$KS" add -f "$ID_SETTING" || die "Could not add $ID_SETTING"
  else
    if ks_has "$PW_SETTING"; then pass "$PW_SETTING is already in the keystore: kept"
    else
      random_secret 40 | "$KS" add -x "$PW_SETTING" >/dev/null
      ks_has "$PW_SETTING" || die "Could not add $PW_SETTING to the keystore"
      pass "$PW_SETTING added (a random password, kept only in this keystore)"
    fi
    printf '%s' "$PW_ID" | "$KS" add -f -x "$ID_SETTING" >/dev/null
    ks_has "$ID_SETTING" || die "Could not add $ID_SETTING to the keystore"
    pass "$ID_SETTING = $PW_ID"
  fi
  fix_keystore_owner
  "$KS" list 2>/dev/null | grep '^cluster\.state\.encryption' | indent
  echo
  info "Do the same on every Elasticsearch node. Then, once, on any node: ./cluster-state-encryption.sh reload"
}

do_reload() {
  local body='{}' kspw nodes failed
  step "Reload the secure settings of every node at once"
  es_plan || die "Cannot read the nodes (HTTP $ES_CODE)"
  nodes=$(awk -F'\t' '{printf "%s ", $3}' <<<"$PLAN")
  if awk -F'\t' '$9 == "todo"' <<<"$PLAN" | grep -q .; then
    die "Not every node runs $TARGET_VERSION yet. Finish the Elasticsearch upgrade first."
  fi
  echo "  Nodes: $nodes"
  confirm "  Did './cluster-state-encryption.sh add' finish on ALL of these nodes?" || die "Run add on every node first."
  if "$KS" has-passwd >/dev/null 2>&1; then
    read -r -s -p "Password of the Elasticsearch keystores: " kspw </dev/tty; echo
    body=$(py 'import json; print(json.dumps({"secure_settings_password": a[0]}))' "$kspw" <<<'{}')
  fi
  printf '%s' "$body" | es_req POST /_nodes/reload_secure_settings -H 'Content-Type: application/json' --data-binary @- ||
    die "The reload failed (HTTP $ES_CODE): $ES_BODY"
  failed=$(py 'print(" ".join("%s: %s" % (n.get("name"), n["reload_exception"].get("reason", "")) for n in d.get("nodes", {}).values() if n.get("reload_exception")))' <<<"$ES_BODY")
  if [ -n "$failed" ]; then fail "The reload failed on: $failed"
  else pass "Secure settings reloaded on $(py 'print(len(d.get("nodes", {})))' <<<"$ES_BODY") nodes"; fi
  encryption_check
}

case ${1:-} in
  add) do_add ;;
  reload) need_password; do_reload ;;
  check) need_password; encryption_check ;;
  *) sed -n '2,16p' "$0"; exit 1 ;;
esac
summary
