#!/usr/bin/env bash
# snapshot.sh - a backup of the whole cluster before the upgrade. Run it on ONE Elasticsearch node.
#
# Usage: ./snapshot.sh [--list]
#   ./snapshot.sh           register SNAPSHOT_REPO the first time (shared folder SNAPSHOT_DIR), check it,
#                           then take snapshot pre-upgrade-<version>-<date> and wait until it is done
#   ./snapshot.sh --list    the last snapshots in the repository
#
# The snapshot holds every index, the cluster settings, templates, ILM policies, and the feature states
# (Kibana's saved objects, security users and roles, ...). It is the only way back: Elasticsearch
# cannot be downgraded. A filesystem repository needs the SAME shared folder (NFS) mounted on every node
# and listed in path.repo in elasticsearch.yml (that change needs a restart of each node: do it first).
set -uo pipefail
. "$(dirname "$0")/lib.sh"
load_env
need_password

[ -n "$SNAPSHOT_REPO" ] || die "SNAPSHOT_REPO is empty in env.sh"

if [ "${1:-}" = --list ]; then
  es_req GET "/_cat/snapshots/$SNAPSHOT_REPO?v&s=start_epoch&h=id,status,start_time,duration,indices,failed_shards" ||
    die "Cannot list the snapshots (HTTP $ES_CODE): $ES_BODY"
  tail -n 10 <<<"$ES_BODY"
  exit 0
fi

step "Snapshot repository '$SNAPSHOT_REPO'"
if es_req GET "/_snapshot/$SNAPSHOT_REPO"; then
  pass "Repository exists: $(py 'r = next(iter(d.values())); print(r.get("type"), r.get("settings", {}).get("location", ""))' <<<"$ES_BODY")"
else
  [ -n "$SNAPSHOT_DIR" ] || die "Repository '$SNAPSHOT_REPO' does not exist and SNAPSHOT_DIR is empty in env.sh.
  Mount one shared folder (NFS) at the same path on every node, add it to path.repo in elasticsearch.yml
  on every node (then restart them one at a time), put the path in SNAPSHOT_DIR, and run this again."
  es_req GET '/_nodes/settings?filter_path=nodes.*.name,nodes.*.settings.path.repo'
  missing=$(py '
want = a[0].rstrip("/")
out = []
for n in (d or {}).get("nodes", {}).values():
    repo = n.get("settings", {}).get("path", {}).get("repo", [])
    repo = [repo] if isinstance(repo, str) else repo
    if not any(want == r.rstrip("/") or want.startswith(r.rstrip("/") + "/") for r in repo):
        out.append(n.get("name", "?"))
print(" ".join(out))
' "$SNAPSHOT_DIR" <<<"$ES_BODY")
  [ -z "$missing" ] || die "path.repo of these nodes does not include $SNAPSHOT_DIR: $missing
  On each: add 'path.repo: [\"$SNAPSHOT_DIR\"]' to /etc/elasticsearch/elasticsearch.yml and restart it, one node at a time."
  es_json PUT "/_snapshot/$SNAPSHOT_REPO" "{\"type\":\"fs\",\"settings\":{\"location\":\"$SNAPSHOT_DIR\"}}" ||
    die "Could not register the repository (HTTP $ES_CODE): $ES_BODY"
  pass "Registered repository '$SNAPSHOT_REPO' at $SNAPSHOT_DIR"
fi
if es_req POST "/_snapshot/$SNAPSHOT_REPO/_verify"; then
  pass "Every node can write to the repository ($(py 'print(len(d.get("nodes", {})))' <<<"$ES_BODY") nodes)"
else
  die "The repository check failed (HTTP $ES_CODE): $(cut -c1-400 <<<"$ES_BODY")
  Usually the shared folder is missing on a node, or user elasticsearch cannot write to it."
fi

step "Snapshot"
NAME=pre-upgrade-$TARGET_VERSION-$(date +%Y%m%d-%H%M)
es_json PUT "/_snapshot/$SNAPSHOT_REPO/$NAME" \
  "{\"include_global_state\":true,\"metadata\":{\"taken_by\":\"elk-upgrade snapshot.sh\",\"reason\":\"before the upgrade to $TARGET_VERSION\"}}" ||
  die "Could not start the snapshot (HTTP $ES_CODE): $ES_BODY"
pass "Started $NAME (indices, cluster state and every feature state)"
state() {
  es_req GET "/_snapshot/$SNAPSHOT_REPO/$NAME" || return 1
  SNAP_STATE=$(json_get snapshots.0.state <<<"$ES_BODY")
  [ "$SNAP_STATE" != IN_PROGRESS ] && [ -n "$SNAP_STATE" ]
}
WAIT_STEP=15 wait_for 21600 "the snapshot (it can take long the first time)" state ||
  die "The snapshot still runs after 6 hours. Watch: GET _snapshot/$SNAPSHOT_REPO/$NAME/_status"
py '
s = d["snapshots"][0]
print("      state %s, %s indices, %s shards (%s failed), %s s" % (s["state"], len(s.get("indices", [])),
      s.get("shards", {}).get("total"), s.get("shards", {}).get("failed"), s.get("duration_in_millis", 0) // 1000))
print("      feature states: " + (", ".join(f["feature_name"] for f in s.get("feature_states", [])) or "none"))
' <<<"$ES_BODY"
case $SNAP_STATE in
  SUCCESS) pass "Snapshot $NAME: SUCCESS. Write its name down: it is your way back" ;;
  PARTIAL) fail "Snapshot $NAME is PARTIAL: some shards were not saved. Fix the cause (GET _snapshot/$SNAPSHOT_REPO/$NAME) and take it again" ;;
  *) fail "Snapshot $NAME: $SNAP_STATE" ;;
esac
summary
