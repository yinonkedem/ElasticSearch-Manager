#!/usr/bin/env bash
# node-token.sh - make an enrollment token for the next Elasticsearch node to join. Run on es node 1, as root.
#
#   ./node-token.sh
#
# Copy the long line it prints, then on the joining node run ./install-elasticsearch.sh and paste it.
# A token works for 30 minutes. Make a new one for each node.
set -uo pipefail
. "$(dirname "$0")/lib.sh"
need_root
load_env
require_role es
systemctl is-active -q elasticsearch || die "Elasticsearch is not running on this node. Run ./install-elasticsearch.sh here first."
if grep -q '^xpack.security.http.ssl.keystore.path: certs/own/' /etc/elasticsearch/elasticsearch.yml; then
  die "This node serves your own certificate on 9200 (use-own-cert.sh), and enrollment tokens need the automatic one.
  Make the token on a node that still has it, or run ./use-own-cert.sh undo here, make the token, then install your certificate again."
fi
token=$(/usr/share/elasticsearch/bin/elasticsearch-create-enrollment-token -s node 2>&1) ||
  die "Could not make a token: $token"
token=$(tail -n1 <<<"$token")
echo
echo "Enrollment token (valid 30 minutes, for ONE node). Copy the whole line:"
echo
printf '%s%s%s\n' "$C_B" "$token" "$C_0"
echo
echo "Then, on the joining node:  ./install-elasticsearch.sh   and paste it when asked."
