# env.example.sh - every variable the runbooks use, with FAKE values.
# Copy it, put in your real values, and load it in each new shell:
#   cp env.example.sh env.sh && vi env.sh && . ./env.sh
# Keep env.sh out of git if it holds anything sensitive (it holds no passwords by design).

# --- Deploy (01-deploy.md) -------------------------------------------------
export HARBOR=harbor.example.local            # Harbor address
export PROJECT=elastic-images                 # your one Harbor project
export IMAGES_DIR=/data/elastic-images        # folder with the image .tar files and eck-operator-<ver>.tgz
export ES_VERSION=9.3.3                       # Elasticsearch and Kibana version
export ES_NS=elastic                          # namespace for Elasticsearch and Kibana
export CLUSTER=es-prod                        # name of the cluster
export STORAGE_CLASS=vsan-default-policy      # from: kubectl get storageclass
export AD_DOMAIN=corp.example.com
export AD_DC=dc1.corp.example.com             # domain controller name or IP
export AD_BIND_DN='svc-elastic@corp.example.com'   # AD service account

# --- After deploy: address and admin password (needs kubectl access) -------
export ES_IP=$(kubectl -n ${ES_NS} get svc ${CLUSTER}-es-http -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null)
export ELASTIC_PW=$(kubectl -n ${ES_NS} get secret ${CLUSTER}-es-elastic-user -o go-template='{{.data.elastic | base64decode}}' 2>/dev/null)

# --- Semantic search (02-semantic-search-e5-nomic.md) -----------------------
export MODELS_DIR=/data/ml-models             # folder with the 6 E5 files on the Linux server
export MODELS_HOST=10.0.0.20                  # IP of the Linux server, as the pods see it
export NOMIC_REMOTE=http://nomic.other-env.example:11434   # the nomic URL you have (no /v1/embeddings)
export NOMIC_MODEL=nomic-embed-text           # model name on that server
export NOMIC_URL=${NOMIC_REMOTE}              # what Elasticsearch calls: Way A = NOMIC_REMOTE, Way B/C = http://${MODELS_HOST}:11434

# --- Logstash (05-logstash.md) ---------------------------------------------
# Logstash uses ES_VERSION, STORAGE_CLASS and the deploy values above.
# For Step 1 there, point IMAGES_DIR at a new, empty folder for the Logstash image:
# export IMAGES_DIR=/data/elastic-images-logstash
export LS_IP=$(kubectl -n ${ES_NS} get svc ${CLUSTER}-ls-beats -o jsonpath='{.status.loadBalancer.ingress[0].ip}' 2>/dev/null)

# --- Upgrade (03-upgrade.md) -------------------------------------------------
export OLD_VERSION=9.3.3
export NEW_VERSION=9.5.7                      # newest 9.5 patch on Elastic's download page
export ECK_NEW=3.5.0                          # newest 3.5 patch
# For the upgrade, point IMAGES_DIR at a new, empty folder for the new files:
# export IMAGES_DIR=/data/elastic-images-9.5
