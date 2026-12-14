#!/usr/bin/env bash
# finish-cluster.sh - close the bootstrap once every node has joined. Run on es node 1, as root.
#
#   ./finish-cluster.sh
#
# Checks that all Elasticsearch nodes from env.sh are in the cluster, then removes
# cluster.initial_master_nodes from this node's elasticsearch.yml (Elastic: remove it once the
# cluster has formed). No restart is needed: Elasticsearch reads that setting only when a brand-new
# cluster starts for the first time. Then it runs the full cluster check.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
need_root
load_env
require_role es
YML=/etc/elasticsearch/elasticsearch.yml

step "All nodes in the cluster?"
need_elastic_password
es_req GET "/_cat/nodes?h=name" || die "Cannot read the node list (HTTP $ES_CODE): $ES_BODY"
missing=0
for n in "${ES_NAMES[@]}"; do
  if grep -qx "$n" <<<"$ES_BODY"; then pass "$n has joined"; else fail "$n is not in the cluster"; missing=1; fi
done
[ $missing -eq 0 ] || die "Install the missing node(s) first (Step 6), then run this again."

step "Remove cluster.initial_master_nodes from $YML"
if yml_active "$YML" cluster.initial_master_nodes >/dev/null; then
  yml_set "$YML" cluster.initial_master_nodes "" unset
  pass "Removed (no restart needed)"
else
  pass "Not set: nothing to do"
fi
yml_active "$YML" cluster.initial_master_nodes >/dev/null && fail "cluster.initial_master_nodes is still active in $YML"
date '+%Y-%m-%d %H:%M:%S' >/etc/elasticsearch/.elk-airgap-cluster-finished   # tells install-elasticsearch.sh not to add it again

summary || exit 1
echo
echo "Running the full cluster check:"
export ELASTIC_PASSWORD   # so check.sh does not ask again
exec bash "$(dirname "$0")/check.sh" cluster
