# env.example.sh - every value the elk-airgap scripts use, with FAKE values.
# shellcheck disable=SC2034   # sourced by lib.sh; every variable is used by the scripts
#
#   cp env.example.sh env.sh && vi env.sh
#
# Every script loads scripts/env.sh by itself, so you never "source" it by hand.
# Use the SAME env.sh on all 5 VMs: each script finds its own VM by IP address.
# env.sh holds no passwords. Keep it out of git anyway (see ../.gitignore): it has your real IPs.

# --- Version: the one line to change for an upgrade -----------------------------
ELASTIC_VERSION=9.3.3
# Only if one product needs a different patch version (normally leave these commented):
# ES_VERSION=9.3.3
# KIBANA_VERSION=9.3.3
# LOGSTASH_VERSION=9.3.3

# --- The 5 VMs ----------------------------------------------------------------------
CLUSTER_NAME=es-prod
ES_NAMES=(es-node1 es-node2 es-node3)         # node.name of each Elasticsearch node
ES_IPS=(10.0.0.11 10.0.0.12 10.0.0.13)        # same order as ES_NAMES; the first one starts the cluster
KIBANA_NAME=kibana1
KIBANA_IP=10.0.0.21
LOGSTASH_NAME=logstash1
LOGSTASH_IP=10.0.0.31

# --- Elasticsearch -----------------------------------------------------------------
ES_DATA_DIR=/var/lib/elasticsearch            # separate data disk? mount it, then put its path here
ES_SNAPSHOT_DIR=                              # optional: shared (NFS) folder mounted on all 3 nodes, for path.repo
DISABLE_SWAP=yes                              # prepare-os.sh turns swap off on the Elasticsearch nodes

# --- Kibana ------------------------------------------------------------------------
KIBANA_PUBLIC_URL=http://${KIBANA_IP}:5601    # the address users type; use a DNS name if you have one

# --- Logstash ----------------------------------------------------------------------
LS_BEATS_PORT=5044                            # Beats senders connect here
LS_TEST_PORT=8080                             # local-only test input (127.0.0.1), used by check.sh
LS_HEAP=1g                                    # -Xms/-Xmx; about half the VM's memory, at most 8g
LS_QUEUE_MAX_BYTES=4gb                        # disk queue; needs this much free space in /var/lib/logstash

# --- Firewall ----------------------------------------------------------------------
FIREWALL_ZONE=                                # empty = firewalld's default zone

# --- remote.sh only (run from the jump host) -------------------------------------------
SSH_USER="admin"                              # a user with sudo on all 5 VMs
REMOTE_DIR=/opt/elk-airgap                    # where the bundle lives on each VM

# --- preflight.sh warning thresholds ------------------------------------------------
MIN_RAM_GB_ES=8
MIN_RAM_GB_KIBANA=4
MIN_RAM_GB_LOGSTASH=4
MIN_CPU=2
MIN_DISK_GB_ES=50                             # free space in ES_DATA_DIR
