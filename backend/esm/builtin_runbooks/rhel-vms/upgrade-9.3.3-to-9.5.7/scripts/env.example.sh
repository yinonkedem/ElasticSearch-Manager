# env.example.sh - the values the upgrade scripts use, with FAKE values.
# shellcheck shell=bash disable=SC2034   # sourced by lib.sh; every variable is used by the scripts
#
#   cp env.example.sh env.sh && vi env.sh
#
# Every script loads scripts/env.sh by itself. Use the SAME env.sh on every server of the cluster:
# each script works out by itself what is installed on the server it runs on.
# env.sh holds no passwords. Keep it out of git anyway: it has your real addresses.

# --- Versions ----------------------------------------------------------------------
FROM_VERSION=9.3.3                         # what the cluster runs now
TARGET_VERSION=9.5.7                       # what it runs after the upgrade

# --- Elasticsearch -----------------------------------------------------------------
ES_HOSTS=(10.0.0.11 10.0.0.12 10.0.0.13)   # EVERY Elasticsearch node, as its HTTP certificate names it (IP or DNS name)
ES_PORT=9200
ES_USER=elastic                            # a superuser; the scripts ask for its password (never stored)
ES_CA=                                     # CA of port 9200; empty = found by itself (/etc/elasticsearch/certs/http_ca.crt, ...)

# --- Backup before the upgrade -------------------------------------------------------------
SNAPSHOT_REPO=backup                       # snapshot repository (snapshot.sh registers it the first time)
SNAPSHOT_DIR=                              # first time only: a shared (NFS) folder listed in path.repo on every node

# --- Kibana and Logstash -----------------------------------------------------------
KIBANA_HOSTS=(10.0.0.21)                   # EVERY Kibana server: all of them stop before the first one is upgraded
KIBANA_PORT=5601
LOGSTASH_HOSTS=(10.0.0.31)                 # every Logstash server
KIBANA_KEEP_ENGLISH=yes                    # 9.5 shows Kibana in the browser's language; yes keeps it in English
