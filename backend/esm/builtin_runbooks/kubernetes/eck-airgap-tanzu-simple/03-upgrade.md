---
topic: Upgrade
platform: kubernetes
kind: runbook
order: 3
---

# Upgrade runbook: Elasticsearch 9.3.3 → 9.5 and ECK 3.3.2 → 3.5 (Tanzu, air-gapped)

Written 2026-12-02. Living version: [Claude doc](https://claude.ai/artifact/5j6Zo67ix2njMQX6EP8zDJ).

## Before you start

This runbook upgrades the cluster you built with [01-deploy.md](01-deploy.md), in a fixed order: snapshot, operator, Elasticsearch, then Kibana. The cluster stays up the whole time. Kibana is unavailable for a minute or two in Step 5.

| Part | From | To | Effect |
| --- | --- | --- | --- |
| ECK operator | 3.3.2 | newest 3.5.x | One rolling restart of all Elasticsearch and Kibana pods |
| Elasticsearch | 9.3.3 | newest 9.5.x (not 9.5.0–9.5.2) | Second rolling restart, one node at a time |
| Kibana | 9.3.3 | same 9.5.x as Elasticsearch | Short Kibana outage |

**One-way door:** once the first node runs 9.5, Elasticsearch cannot go back to 9.3. The snapshot in Step 1 is the only way back.

**Set these variables** in the shell on the Linux server. Reuse `HARBOR`, `PROJECT`, `ES_NS` and `CLUSTER` from the deploy runbook; the values below are fake.

```bash
export HARBOR=harbor.example.local
export PROJECT=elastic-images
export ES_NS=elastic
export CLUSTER=es-prod
export OLD_VERSION=9.3.3
export NEW_VERSION=9.5.7                    # newest 9.5 patch on Elastic's download page
export ECK_NEW=3.5.0                        # newest 3.5 patch
export IMAGES_DIR=/data/elastic-images-9.5  # new, empty folder for the new files
export ES_IP=$(kubectl -n ${ES_NS} get svc ${CLUSTER}-es-http -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
export ELASTIC_PW=$(kubectl -n ${ES_NS} get secret ${CLUSTER}-es-elastic-user -o go-template='{{.data.elastic | base64decode}}')
```

Work in the folder that holds `elasticsearch.yaml` and `kibana.yaml` from the deploy runbook, and copy both files first: `cp elasticsearch.yaml elasticsearch.yaml.9.3.3; cp kibana.yaml kibana.yaml.9.3.3`.

**Quick checks**

```bash
# 1. Health must be green, with 3 nodes
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cluster/health?pretty" | grep -E '"status"|number_of_nodes'

# 2. Disk use below 85% on every node (the point where Elasticsearch stops placing shards)
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cat/allocation?v&h=node,disk.percent"

# 3. No critical deprecation issues
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_migration/deprecations?pretty" | grep -c '"level" : "critical"'   # expect 0

# 4. kubectl must be close to the cluster version (1.31-1.33 for your 1.32 cluster)
kubectl version
```

Also skim the release notes for ECK 3.4 and 3.5, and for Elasticsearch and Kibana 9.4 and 9.5, for anything that touches your setup: AD, `semantic_text`, inference endpoints or plain-http settings. Plan the work for a quiet hour.

## Step 1 — Take a snapshot

A snapshot is a copy of all indices, the cluster settings and the stored E5 model, kept outside the cluster. If the upgrade fails, you restore it into a fresh 9.3.3 cluster. Elasticsearch needs a place to write it, called a repository; pick the option that matches the storage you have. Setting it up changes `elasticsearch.yaml` once, which costs one extra rolling restart now, and the repository stays for regular backups afterwards.

**1.1 Option A — NFS share.** You need an NFS export that every worker node can mount (the nodes need an NFS client) and that user ID 1000 can write to, for example with export options `all_squash,anonuid=1000,anongid=1000`. In `elasticsearch.yaml`, add the four marked parts:

```yaml
    config:
      ingest.geoip.downloader.enabled: false
      path.repo: ["/mnt/snapshots"]                       # (1) add
      xpack.security.authc.realms.active_directory.ad1:
      ...
        containers:
        - name: elasticsearch
          volumeMounts:                                  # (2) add, under the elasticsearch container
          - name: snapshots
            mountPath: /mnt/snapshots
          resources:
          ...
        volumes:                                         # (3) add, at the same level as containers:
        - name: snapshots
          nfs:
            server: nfs.example.local                    # (4) your NFS server
            path: /exports/es-snapshots                  #     and export path
```

Then register the repository (after 1.3):

```bash
curl -s -u "elastic:$ELASTIC_PW" -X PUT "http://${ES_IP}:9200/_snapshot/backup" -H 'Content-Type: application/json' \
  -d "{ \"type\": \"fs\", \"settings\": { \"location\": \"/mnt/snapshots/${CLUSTER}\" } }"
```

**1.2 Option B — S3-compatible storage** (for example MinIO). You need its address, a bucket and an access key. The keys go into the keystore through a secret; the address goes into `elasticsearch.yaml`.

```bash
read -r  -p 'S3 access key: ' S3_KEY
read -rs -p 'S3 secret key: ' S3_SECRET; echo
kubectl -n ${ES_NS} create secret generic snapshot-s3 \
  --from-literal=s3.client.default.access_key="$S3_KEY" \
  --from-literal=s3.client.default.secret_key="$S3_SECRET"
unset S3_SECRET
```

```yaml
  secureSettings:
  - secretName: ad-bind-password
  - secretName: snapshot-s3                              # (1) add
  ...
    config:
      ingest.geoip.downloader.enabled: false
      s3.client.default.endpoint: "http://minio.example.local:9000"   # (2) add: your address, with http:// or https://
      s3.client.default.path_style_access: true                       #     add
```

Then register the repository (after 1.3):

```bash
curl -s -u "elastic:$ELASTIC_PW" -X PUT "http://${ES_IP}:9200/_snapshot/backup" -H 'Content-Type: application/json' \
  -d '{ "type": "s3", "settings": { "bucket": "es-snapshots" } }'
```

**1.3 Apply, register, check.** Apply the edited file, wait for green, run the register command of your option, then let Elasticsearch test the repository from every node:

```bash
kubectl apply -f elasticsearch.yaml
kubectl -n ${ES_NS} get elasticsearch -w          # rolling restart; wait for green; Ctrl+C
# ... register command from 1.1 or 1.2 ...
curl -s -u "elastic:$ELASTIC_PW" -X POST "http://${ES_IP}:9200/_snapshot/backup/_verify?pretty"   # lists all 3 nodes
```

**1.4 Take the snapshot and check it.** `include_global_state` also saves the cluster settings, role mappings and the E5 model.

```bash
curl -s -u "elastic:$ELASTIC_PW" -X PUT \
  "http://${ES_IP}:9200/_snapshot/backup/pre-upgrade-${OLD_VERSION}?wait_for_completion=true" \
  -H 'Content-Type: application/json' -d '{ "indices": "*", "include_global_state": true }' | head -c 400; echo

curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_snapshot/backup/pre-upgrade-${OLD_VERSION}?pretty" | grep '"state"'
# expect: "state" : "SUCCESS"
```

Do not continue until the state is `SUCCESS`.

**1.5 Optional: daily snapshots from now on.** One policy keeps two weeks of daily snapshots:

```bash
curl -s -u "elastic:$ELASTIC_PW" -X PUT "http://${ES_IP}:9200/_slm/policy/daily" -H 'Content-Type: application/json' -d '{
  "schedule": "0 30 1 * * ?",
  "name": "<daily-{now/d}>",
  "repository": "backup",
  "config": { "include_global_state": true },
  "retention": { "expire_after": "14d", "min_count": 5, "max_count": 30 }
}'
```

## Step 2 — Bring the new images and chart into Harbor

The same way as Step 1 of the deploy runbook, with four new files in a new folder so the old images are not pushed again.

**2.1 On a machine with internet access**

```bash
export NEW_VERSION=9.5.7 ECK_NEW=3.5.0          # same values as "Before you start"
docker pull --platform linux/amd64 docker.elastic.co/elasticsearch/elasticsearch:${NEW_VERSION}
docker pull --platform linux/amd64 docker.elastic.co/kibana/kibana:${NEW_VERSION}
docker pull --platform linux/amd64 docker.elastic.co/eck/eck-operator:${ECK_NEW}
docker save -o elasticsearch-${NEW_VERSION}.tar docker.elastic.co/elasticsearch/elasticsearch:${NEW_VERSION}
docker save -o kibana-${NEW_VERSION}.tar        docker.elastic.co/kibana/kibana:${NEW_VERSION}
docker save -o eck-operator-${ECK_NEW}.tar       docker.elastic.co/eck/eck-operator:${ECK_NEW}
helm repo add elastic https://helm.elastic.co && helm repo update
helm pull elastic/eck-operator --version ${ECK_NEW}      # -> eck-operator-3.5.0.tgz
```

Carry the 3 `.tar` files and the `.tgz` into the air gap, to `${IMAGES_DIR}` on the Linux server.

**2.2 On the Linux server**

```bash
ls -lh ${IMAGES_DIR}            # 3 .tar + eck-operator-${ECK_NEW}.tgz
bash scripts/push-images.sh     # reads IMAGES_DIR
```

**Check:** the script ends by listing `${HARBOR}/${PROJECT}/elasticsearch:${NEW_VERSION}`, `kibana:${NEW_VERSION}` and `eck-operator:${ECK_NEW}`. In Harbor, the old 9.3.3 and 3.3.2 tags stay next to the new ones; keep them until the upgrade is finished.

## Step 3 — Upgrade the ECK operator

Helm replaces the operator and updates the CRDs in the same step. The new operator then rolls every Elasticsearch and Kibana pod once, one at a time, on the same 9.3.3 version; ECK 3.4 and later restart managed pods on upgrade, and you pass 3.4 on the way to 3.5.

**3.1 Compare with the original install.** The upgrade must repeat the same settings; this shows what they were:

```bash
helm list -n elastic-system                         # elastic-operator, chart eck-operator-3.3.2
helm get values elastic-operator -n elastic-system  # the --set values used at install
```

**3.2 Upgrade.** Same `--set` flags as the install, only the tag and chart file change. Do not use `--reuse-values`: Helm can then miss settings that are new in the 3.5 chart.

```bash
helm upgrade elastic-operator ${IMAGES_DIR}/eck-operator-${ECK_NEW}.tgz -n elastic-system \
  --set image.repository=${HARBOR}/${PROJECT}/eck-operator \
  --set image.tag=${ECK_NEW} \
  --set 'imagePullSecrets[0].name=regcred' \
  --set config.containerRegistry=${HARBOR} \
  --set config.containerRepository=${PROJECT} \
  --set telemetry.disabled=true \
  --wait --timeout 5m
```

**3.3 Check the operator**

```bash
kubectl -n elastic-system get sts elastic-operator -o jsonpath='{.spec.template.spec.containers[0].image}'; echo   # ...eck-operator:3.5.0
kubectl -n elastic-system get pods                                     # elastic-operator-0  1/1  Running
kubectl -n elastic-system logs sts/elastic-operator | grep -i error    # expect nothing
```

**3.4 Wait for the restart to finish.** The pods restart one by one; the cluster goes yellow while one is down, and back to green.

```bash
kubectl -n ${ES_NS} get pods -w                    # each pod's AGE resets in turn; Ctrl+C when all 4 are Running
kubectl -n ${ES_NS} get elasticsearch,kibana       # HEALTH green, PHASE Ready, VERSION still 9.3.3
```

Do not start Step 4 until Elasticsearch is green and `Ready`. Two rolling restarts on top of each other are hard to follow.

## Step 4 — Upgrade Elasticsearch

You change one value in `elasticsearch.yaml`; ECK does the rest. It upgrades one node at a time and waits for the cluster to recover before taking the next, so searches and indexing keep working. During the upgrade the cluster may stay yellow for a while: copies of shards that live on an upgraded node cannot be placed on a node that still runs 9.3.3. That clears when the last node is done.

**4.1 Change the version.** The `version:` and `image:` lines both carry it.

```bash
cp elasticsearch.yaml elasticsearch.yaml.before-upgrade   # includes the Step 1 changes
sed -i "s/9\.3\.3/${NEW_VERSION}/g" elasticsearch.yaml
diff elasticsearch.yaml.before-upgrade elasticsearch.yaml  # exactly 2 lines changed: version: and image:
```

**4.2 Apply and watch**

```bash
kubectl apply -f elasticsearch.yaml
kubectl -n ${ES_NS} get elasticsearch -w          # PHASE ApplyingChanges ... Ready; VERSION moves to the new one at the end
```

In a second terminal you can follow node by node:

```bash
watch -n 10 "curl -s -u elastic:$ELASTIC_PW 'http://${ES_IP}:9200/_cat/nodes?h=name,version,master'"
```

**4.3 Done when:** all 3 nodes show the new version, health is green, and `PHASE` is `Ready`:

```bash
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cat/nodes?v&h=name,version,node.role,master"
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cluster/health?pretty" | grep '"status"'
```

## Step 5 — Upgrade Kibana

Start only after Step 4 is complete: Kibana must never be newer than Elasticsearch. ECK stops the old Kibana before it starts the new one, because two Kibana versions cannot share one cluster, so Kibana is unavailable for a minute or two. On first start, the new Kibana updates its saved objects (dashboards, settings) to the new format.

```bash
cp kibana.yaml kibana.yaml.before-upgrade
sed -i "s/9\.3\.3/${NEW_VERSION}/g" kibana.yaml
diff kibana.yaml.before-upgrade kibana.yaml        # exactly 2 lines changed: version: and image:

kubectl apply -f kibana.yaml
kubectl -n ${ES_NS} get kibana -w                  # HEALTH green, VERSION = the new one; Ctrl+C
kubectl -n ${ES_NS} logs deploy/${CLUSTER}-kb -f   # optional: follow the start-up; "Kibana is now available"
```

Then open Kibana in the browser and log in once with an AD account and once as `elastic`.

## Step 6 — Final checks

The upgrade is done when all eight boxes are ticked.

- [ ] Operator runs `eck-operator:${ECK_NEW}`
- [ ] `kubectl get elasticsearch` shows `HEALTH green`, `NODES 3`, `VERSION ${NEW_VERSION}`, `PHASE Ready`
- [ ] `_cat/nodes` shows the new version on all 3 nodes
- [ ] `kubectl get kibana` shows `HEALTH green` and the new version
- [ ] AD users and `elastic` can log in to Kibana
- [ ] The E5 model is `started` and returns an embedding
- [ ] The `nomic` endpoint returns an embedding (if you set it up)
- [ ] A semantic search on `docs-e5` (and `docs-nomic`) still returns results

```bash
kubectl -n elastic-system get sts elastic-operator -o jsonpath='{.spec.template.spec.containers[0].image}'; echo
kubectl -n ${ES_NS} get elasticsearch,kibana
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cat/nodes?v&h=name,version,master"

# E5
curl -s -u "elastic:$ELASTIC_PW" \
  "http://${ES_IP}:9200/_ml/trained_models/.multilingual-e5-small_linux-x86_64/_stats?pretty" | grep '"state"'
curl -s -u "elastic:$ELASTIC_PW" -X POST "http://${ES_IP}:9200/_inference/text_embedding/e5" \
  -H 'Content-Type: application/json' -d '{ "input": "hello world" }' | head -c 200; echo

# nomic
curl -s -u "elastic:$ELASTIC_PW" -X POST "http://${ES_IP}:9200/_inference/text_embedding/nomic" \
  -H 'Content-Type: application/json' -d '{ "input": "hello world" }' | head -c 200; echo

# semantic search still works
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/docs-e5/_search?pretty" -H 'Content-Type: application/json' \
  -d '{ "query": { "semantic": { "field": "content", "query": "how do I run search on k8s?" } } }' | grep -m1 '"total"' -A2
```

**Afterwards:** take a fresh snapshot, for example `post-upgrade-${NEW_VERSION}`, so the newest restore point matches the version you run. Replace `9.3.3` with the new version in your copies of the deploy runbook's variables. The old images can stay in Harbor until you are sure you will not need them.

## Troubleshooting

```bash
kubectl -n elastic-system logs sts/elastic-operator --tail=100
kubectl -n ${ES_NS} get elasticsearch ${CLUSTER} -o jsonpath='{.status}'; echo     # what ECK is waiting for
kubectl -n ${ES_NS} describe pod ${CLUSTER}-es-default-0                         # Events at the bottom
kubectl -n ${ES_NS} logs ${CLUSTER}-es-default-0 -c elasticsearch --tail=100
```

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `_verify` in 1.3 fails | NFS: share not mounted or not writable by user 1000. S3: wrong address, keys or bucket | NFS: check export options and that `/mnt/snapshots` exists in the pod. S3: check `s3.client.default.endpoint` and the `snapshot-s3` secret |
| Pods stuck `ContainerCreating` after 1.3 (NFS) | Node cannot mount the NFS share | `kubectl describe pod` shows the mount error; fix the export or the node's NFS client, or use Option B |
| `helm upgrade` fails | Wrong chart path, or a `--set` value differs from the install | `helm history elastic-operator -n elastic-system`; compare with `helm get values` from 3.1 and retry |
| Operator pod in `ImagePullBackOff` | `eck-operator:${ECK_NEW}` not in Harbor, or a tag typo | Check Harbor; fix the tag and run the `helm upgrade` again |
| `ImagePullBackOff` on an Elasticsearch or Kibana pod | The new image is not in Harbor under that name | Compare the image in `describe pod` with Harbor; push it (Step 2); the pod retries by itself |
| `PHASE` stays `ApplyingChanges` for a long time | ECK waits for green before the next node; shards are still recovering | `_cluster/health`; `_cat/recovery?active_only=true&v`. Wait while recoveries move |
| Yellow with unassigned shards after all nodes are upgraded | A shard cannot be placed | `curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cluster/allocation/explain?pretty"` explains why |
| A new pod crashes (`CrashLoopBackOff`) | A setting in `elasticsearch.yaml` is no longer accepted by the new version | The pod log names it; fix it in `elasticsearch.yaml` and apply. Do not go back to 9.3.3 on that node |
| Kibana stays unhealthy after Step 5 | Kibana is newer than Elasticsearch, or saved-object migration failed | Finish Step 4 first; read the Kibana log for the migration error |
| E5 not `started` after the upgrade | Not enough ML memory, or the deployment did not restart | Check `_ml/trained_models/_stats` and the troubleshooting in [02-semantic-search-e5-nomic.md](02-semantic-search-e5-nomic.md) |

## If it goes wrong

What you can undo depends on where you are.

| Where | Can you go back? | How |
| --- | --- | --- |
| Step 1 or 2 | Yes, nothing changed | Stop here |
| Step 3 (operator) | Yes | `helm rollback elastic-operator <revision> -n elastic-system` (revision from `helm history`). The pods restart once more |
| Step 4, after the first node runs the new version | No | Elasticsearch cannot downgrade nodes. Fix the cause and finish the upgrade (Troubleshooting) |
| Disaster during or after Step 4 | Only by restoring | Build a fresh 9.3.3 cluster with the deploy runbook (new `CLUSTER` name, so no old disks are reused), register the same repository, restore `pre-upgrade-9.3.3` |

Restore command for the last row, run against the fresh cluster:

```bash
curl -s -u "elastic:$ELASTIC_PW" -X POST \
  "http://${ES_IP}:9200/_snapshot/backup/pre-upgrade-9.3.3/_restore?wait_for_completion=true" \
  -H 'Content-Type: application/json' -d '{ "indices": "*", "include_global_state": true }'
```

Data written after the snapshot is not in it. Keep writes paused, or plan to re-send them, if a restore is possible.

## Sources

- [Elastic: Upgrade ECK](https://www.elastic.co/docs/deploy-manage/upgrade/orchestrator/upgrade-cloud-on-k8s)
- [Elastic: ECK supported versions](https://www.elastic.co/docs/deploy-manage/deploy/cloud-on-k8s)
- [Elastic: ECK release notes](https://www.elastic.co/docs/release-notes/cloud-on-k8s)
- [Elastic: Prepare to upgrade](https://www.elastic.co/docs/deploy-manage/upgrade/prepare-to-upgrade)
- [Elastic: Upgrade Elasticsearch](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/elasticsearch)
- [Elastic: Snapshots on ECK](https://www.elastic.co/docs/deploy-manage/tools/snapshot-and-restore/cloud-on-k8s)
- [Elastic: S3 repository](https://www.elastic.co/docs/deploy-manage/tools/snapshot-and-restore/s3-repository)
- [Elastic forum: avoid 9.5.0–9.5.2](https://discuss.elastic.co/t/release-version-dates/390130)
