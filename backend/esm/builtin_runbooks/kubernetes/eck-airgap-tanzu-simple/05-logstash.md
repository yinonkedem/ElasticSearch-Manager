---
topic: Logstash
platform: kubernetes
kind: runbook
order: 5
---

# Add Logstash: Logstash on ECK next to the existing cluster, pipelines from Kibana (Tanzu, air-gapped)

Written 2026-12-02.

## Before you start

This runbook adds one Logstash pod to the cluster you built with [01-deploy.md](01-deploy.md). The same ECK operator manages it, in the same namespace. ECK connects it to Elasticsearch by itself: it creates a Logstash user in Elasticsearch and hands Logstash the address, user and password, so you manage no passwords.

You write the pipelines in Kibana (**Stack Management → Ingest → Logstash Pipelines**), not in a file. This is Elastic's centralized pipeline management: Kibana stores each pipeline in Elasticsearch, and Logstash checks every 5 seconds for new or changed ones and runs them. It needs a paid license; your Enterprise license covers it.

| Part | Value |
| --- | --- |
| Logstash version | The same as Elasticsearch (9.3.3, or the version you upgraded to) |
| Pods | 1, with 1–2 CPU and 2 GiB memory |
| Pipelines | Written in Kibana; Logstash runs every pipeline you create there |
| Disk | 10 GiB per pod, for a disk queue: events wait there while Elasticsearch is unreachable |
| Ports | 5044 Beats, through a LoadBalancer IP; 8080 test input and 9600 monitoring API, inside the cluster only |
| Image | `${HARBOR}/${PROJECT}/logstash:<version>`, in your one Harbor project |

**Set these variables** in the shell on the Linux server. Reuse the values from the deploy runbook; the ones below are fake.

```bash
export HARBOR=harbor.example.local
export PROJECT=elastic-images
export ES_NS=elastic
export CLUSTER=es-prod
export STORAGE_CLASS=vsan-default-policy
export ES_VERSION=9.3.3                          # must match the running Elasticsearch: check 1 below
export IMAGES_DIR=/data/elastic-images-logstash  # new, empty folder for the Logstash image
export ES_IP=$(kubectl -n ${ES_NS} get svc ${CLUSTER}-es-http -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
export ELASTIC_PW=$(kubectl -n ${ES_NS} get secret ${CLUSTER}-es-elastic-user -o go-template='{{.data.elastic | base64decode}}')
```

Work in the folder that holds `elasticsearch.yaml` and `kibana.yaml` from the deploy runbook, so `logstash.yaml` ends up next to them.

**Six quick checks**

1. **Version.** The `VERSION` column is what `ES_VERSION` must be. If you upgraded with [03-upgrade.md](03-upgrade.md), it is the new version.
   ```bash
   kubectl -n ${ES_NS} get elasticsearch ${CLUSTER}
   ```
2. **License.** Pipelines from Kibana need a paid license.
   ```bash
   curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_license" | grep '"type"'   # enterprise
   ```
3. **The operator knows Logstash.** The ECK Helm chart installs this CRD; it must exist.
   ```bash
   kubectl get crd logstashes.logstash.k8s.elastic.co
   ```
4. **Capacity.** One worker needs 1 CPU and 2 GiB free on top of what runs now.
   ```bash
   kubectl describe nodes | grep -A8 'Allocated resources'
   ```
5. **LoadBalancer.** The Tanzu load balancer must have one more free IP for Logstash. If you are not sure, ask the vSphere / NSX admin before you start.
6. **Senders.** List the machines that will send data. The firewall must let them reach the new LoadBalancer IP on TCP 5044.

**Security note:** like the rest of this setup, port 5044 is plain TCP with no password. Anyone who can reach the IP can send events, so limit who can reach it with your firewall. Anyone with the `logstash_admin` role in Kibana (and every `superuser`) can change what Logstash does, so keep that role to your admins. Logstash logs in to Elasticsearch with the user ECK created; its password stays in a Kubernetes secret and never appears in a pipeline.

## Step 1 — Bring the Logstash image into Harbor

The same way as Step 1 of the deploy runbook, with one new file in a new folder so the other images are not pushed again.

**1.1 On the Windows computer with internet access** (it needs Docker Desktop with Linux containers; [windows-downloads.md](windows-downloads.md) has the one-time checks). In PowerShell:

```powershell
$v   = "9.3.3"                                      # same value as ES_VERSION in "Before you start"
$dir = "C:\elastic-transfer\logstash-$v"
New-Item -ItemType Directory -Force $dir | Out-Null
Set-Location $dir
docker pull --platform linux/amd64 "docker.elastic.co/logstash/logstash:$v"
docker save --platform linux/amd64 -o "logstash-$v.tar" "docker.elastic.co/logstash/logstash:$v"

# checksum file for the check in 1.2 (written without a BOM, which Linux sha256sum cannot read)
$lines = Get-ChildItem -File | Where-Object Name -ne 'SHA256SUMS.txt' | ForEach-Object {
  '{0}  {1}' -f (Get-FileHash -Algorithm SHA256 $_.FullName).Hash.ToLower(), $_.Name
}
[IO.File]::WriteAllText("$PWD\SHA256SUMS.txt", ($lines -join "`n") + "`n")
Get-ChildItem                                        # logstash-9.3.3.tar, SHA256SUMS.txt
```

Carry both files into the air gap, to `${IMAGES_DIR}` on the Linux server. Keep the `.tar` packed: do not open it on Windows.

From a Linux machine with internet access instead: `docker pull` and `docker save` as above, then `sha256sum logstash-*.tar > SHA256SUMS.txt`.

**1.2 On the Linux server**

```bash
ls -lh ${IMAGES_DIR}                                 # logstash-9.3.3.tar, SHA256SUMS.txt
(cd ${IMAGES_DIR} && sha256sum -c SHA256SUMS.txt)    # logstash-9.3.3.tar: OK
bash scripts/push-images.sh                          # reads IMAGES_DIR; asks for your Harbor login once
```

**Check:** the script ends by listing `${HARBOR}/${PROJECT}/logstash:${ES_VERSION}`. In the Harbor UI, the project now shows a fourth repository, `logstash`.

## Step 2 — Deploy Logstash

The block writes `logstash.yaml` with your variables already filled in, then applies it. Keep the file: it is your record of the deployment. The same content is in [`manifests/logstash.yaml`](manifests/logstash.yaml) as a template for `envsubst`.

The backslashes in `\${ECK_ES_HOSTS}`, `\${ECK_ES_USER}` and `\${ECK_ES_PASSWORD}` are on purpose. They keep the shell from filling those three in, so they reach Logstash as written; Logstash fills them in when it starts.

```bash
cat > logstash.yaml <<EOF
apiVersion: logstash.k8s.elastic.co/v1alpha1
kind: Logstash
metadata:
  name: ${CLUSTER}
  namespace: ${ES_NS}
spec:
  version: ${ES_VERSION}                  # same version as Elasticsearch
  image: ${HARBOR}/${PROJECT}/logstash:${ES_VERSION}
  count: 1
  elasticsearchRefs:
  - name: ${CLUSTER}                      # the Elasticsearch cluster from 01-deploy.md
    clusterName: eck                      # -> ECK_ES_HOSTS, ECK_ES_USER, ECK_ES_PASSWORD
  config:                                 # logstash.yml
    xpack.management.enabled: true        # pipelines come from Kibana, not from this file
    xpack.management.pipeline.id: ["*"]   # run every pipeline created in Kibana
    xpack.management.elasticsearch.hosts: ["\${ECK_ES_HOSTS}"]
    xpack.management.elasticsearch.username: "\${ECK_ES_USER}"
    xpack.management.elasticsearch.password: "\${ECK_ES_PASSWORD}"
  services:
  - name: beats                           # -> service ${CLUSTER}-ls-beats
    service:
      spec:
        type: LoadBalancer                # senders connect to <EXTERNAL-IP>:5044
        ports:
        - name: beats
          port: 5044
          targetPort: 5044
          protocol: TCP
  - name: api                             # the monitoring API on 9600 (${CLUSTER}-ls-api)
    tls:
      selfSignedCertificate:
        disabled: true                    # plain http, no certificates
  podTemplate:
    spec:
      imagePullSecrets:
      - name: regcred
      containers:
      - name: logstash
        env:
        - name: LS_JAVA_OPTS
          value: "-Xms1g -Xmx1g"          # heap: half the memory
        resources:
          requests:
            cpu: "1"
            memory: 2Gi
          limits:
            cpu: "2"
            memory: 2Gi
  volumeClaimTemplates:
  - metadata:
      name: logstash-data                 # keep this exact name; holds the disk queue
    spec:
      accessModes: ["ReadWriteOnce"]
      storageClassName: ${STORAGE_CLASS}
      resources:
        requests:
          storage: 10Gi
EOF

grep -cF '${ECK_ES_' logstash.yaml                 # 3: the variables survived
kubectl apply -f logstash.yaml
kubectl -n ${ES_NS} get logstash -w                # wait for HEALTH green, AVAILABLE 1, EXPECTED 1; Ctrl+C
```

What each part does:

| Part | What it does |
| --- | --- |
| `elasticsearchRefs` | ECK creates the Logstash user in Elasticsearch and gives the pod `ECK_ES_HOSTS`, `ECK_ES_USER` and `ECK_ES_PASSWORD`. That user may also read the pipelines you save in Kibana, so Logstash needs no second user. |
| `config` | The `xpack.management` settings make Logstash take its pipelines from Kibana. `["*"]` means every pipeline you create there runs on this Logstash. |
| `services` | `beats` gets a LoadBalancer IP for port 5044. Any other port a Kibana pipeline listens on must be added here too (Step 7). `api` stays inside the cluster; ECK would serve it over https by default, and this turns that off. |
| `podTemplate` | Pulls from Harbor with `regcred`, as the other pods do, and sets the size. |
| `volumeClaimTemplates` | 10 GiB per pod for the disk queue you switch on in Step 4. Its name must stay `logstash-data`, the folder Logstash keeps its data in. |

There is no pipeline in this file. Logstash ignores local pipelines when it takes them from Kibana.

## Step 3 — Check Logstash

Logstash is up, but has nothing to run yet: you create the pipeline in Step 4.

```bash
kubectl -n ${ES_NS} get pod ${CLUSTER}-ls-0 -o wide           # 1/1 Running
kubectl -n ${ES_NS} get pvc logstash-data-${CLUSTER}-ls-0     # Bound, 10Gi
kubectl -n ${ES_NS} get svc ${CLUSTER}-ls-beats               # EXTERNAL-IP = the address senders use
export LS_IP=$(kubectl -n ${ES_NS} get svc ${CLUSTER}-ls-beats -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
kubectl -n ${ES_NS} logs ${CLUSTER}-ls-0 -c logstash | grep -iE 'error|license'   # expect nothing
```

The monitoring API answers inside the cluster. `port-forward` brings it to the Linux server for a moment:

```bash
kubectl -n ${ES_NS} port-forward svc/${CLUSTER}-ls-api 9600:9600 >/dev/null & PF=$!
sleep 3
curl -s "http://localhost:9600/?pretty" | grep -E '"version"|"status"'        # "status" : "green"
kill $PF
```

## Step 4 — Create the pipeline in Kibana

Log in to Kibana as `elastic` or as an AD admin (role `superuser`). Open **Stack Management → Ingest → Logstash Pipelines → Create pipeline**, and fill in:

| Field | Value |
| --- | --- |
| Pipeline ID | `main` (letters, digits, `_` and `-`; it must start with a letter or `_`) |
| Description | Beats to Elasticsearch |
| Pipeline | The text below |
| Queue type | `persisted`, so events wait on the disk while Elasticsearch is unreachable |
| Queue max bytes | `4` `gb` |
| Other settings | Leave as they are |

```
input {
  beats { port => 5044 }        # Filebeat, Winlogbeat, Metricbeat ...
  http  { port => 8080 }        # test input for Step 5; delete this line when you no longer need it
}
output {
  elasticsearch {
    hosts => [ "${ECK_ES_HOSTS}" ]
    user => "${ECK_ES_USER}"
    password => "${ECK_ES_PASSWORD}"
    data_stream => "true"
    data_stream_dataset => "logstash"     # -> data stream logs-logstash-default
  }
}
```

Copy the three `${ECK_ES_...}` lines exactly. Logstash replaces them in the pod with the address and the user ECK made, so no password is stored in Kibana. Elastic's examples also use `${ECK_ES_SSL_CERTIFICATE_AUTHORITY}`, but ECK only creates that variable when Elasticsearch uses https. Do not add that line: with your plain-http cluster, the pipeline would fail to start.

Click **Create and deploy**. Within a few seconds Logstash starts it:

```bash
kubectl -n ${ES_NS} logs ${CLUSTER}-ls-0 -c logstash | grep -iE 'pipeline started|error'
# expect: Pipeline started {"pipeline.id"=>"main"} and no errors
```

**Other AD users who should edit pipelines** need the `logstash_admin` role. Add it in their role mapping in Kibana (01 Step 5.2), or make a new mapping for a group such as `CN=Logstash-Admins,...`. Admins mapped to `superuser` already have it.

## Step 5 — Send a test event

The test input on 8080 lets you check the whole path to Elasticsearch before any sender is set up.

```bash
kubectl -n ${ES_NS} port-forward pod/${CLUSTER}-ls-0 8080:8080 >/dev/null & PF=$!
sleep 3
curl -s -X POST "http://localhost:8080" -H 'Content-Type: application/json' \
  -d '{ "message": "hello from the logstash runbook" }'; echo    # prints: ok
kill $PF
sleep 5
curl -s -u "elastic:$ELASTIC_PW" \
  "http://${ES_IP}:9200/logs-logstash-default/_search?q=message:runbook&pretty" | grep -E '"value"|"message"'
# expect: "value" : 1 and your message
```

**Connect a real sender.** On each machine that sends, point Beats at Logstash instead of Elasticsearch. For Filebeat, in `filebeat.yml`:

```yaml
output.logstash:
  hosts: ["<Logstash EXTERNAL-IP>:5044"]
# Comment out the whole output.elasticsearch section: Beats accept only one output.
```

Then, on that machine:

```bash
filebeat test output                                            # talks to <IP>:5044 ... OK
timeout 3 bash -c "</dev/tcp/<Logstash EXTERNAL-IP>/5044" && echo open   # if the test fails: is the port reachable?
```

Winlogbeat and Metricbeat use the same `output.logstash` block.

## Step 6 — See the data in Kibana

1. Open Kibana and go to **Discover**.
2. Open the data view menu (top left) and choose **Create a data view**.
3. Name it `logs-logstash`, set the index pattern to `logs-logstash-*`, keep `@timestamp` as the timestamp field, and save.
4. Set the time range to the last 15 minutes. The test event from Step 5 is there.

AD users see the data according to their role mapping: `viewer` and `editor` can read it.

## Step 7 — Change pipelines later

All pipeline work happens in Kibana, under **Stack Management → Ingest → Logstash Pipelines**. Logstash checks for changes every 5 seconds and applies them without restarting. If the new text has an error, the log shows it, and Logstash keeps running the previous version of that pipeline until you fix it.

- **Edit** a pipeline: open it, change it, save.
- **Add** a pipeline: **Create pipeline** with a new ID. Because of `["*"]` in `logstash.yaml`, Logstash runs it too. Each pipeline needs its own input ports: two pipelines cannot both listen on 5044.
- **Delete** a pipeline: Logstash first finishes the events already inside it, then stops it. Senders to its port then fail.

**A new input port** also needs a change in `logstash.yaml`, so the LoadBalancer passes it. For example, syslog over TCP on 5514: put `syslog { port => 5514 }` in the pipeline in Kibana, then add the port under `services` → `beats` → `ports` and apply:

```yaml
        - name: syslog
          port: 5514
          targetPort: 5514
          protocol: TCP
```

The syslog input also listens on UDP 5514, but this service passes only TCP. Changing a service does not restart Logstash.

**One data stream per source.** Each event goes to the data stream named by its `data_stream.dataset` field when it has one, and to `logs-logstash-default` when it does not. Set the field in a `filter` block between `input` and `output`:

```
filter {
  if [agent][type] == "winlogbeat" {
    mutate { add_field => { "[data_stream][dataset]" => "windows" } }   # -> logs-windows-default
  }
}
```

Dataset names must be lowercase, with no `-` or spaces.

**Index names.** The user ECK made for Logstash may write only to `logs-*`, `metrics-*`, `traces-*`, `synthetics-*`, `logstash-*` and `ecs-logstash-*`. Keep your names inside those, or Elasticsearch refuses the events (403 in the Logstash log).

**More capacity.** `count: 2` in `logstash.yaml` adds a second pod with its own disk; it needs another 1 CPU and 2 GiB. Both pods run every Kibana pipeline, and the LoadBalancer spreads sender connections between them. The test input on 8080 works per pod, so for Step 5 keep using `pod/${CLUSTER}-ls-0`.

## Step 8 — Final checks

Logstash is done when all eight boxes are ticked.

- [ ] `kubectl -n ${ES_NS} get logstash` shows `HEALTH green`, `AVAILABLE 1`, `EXPECTED 1` and the same `VERSION` as Elasticsearch
- [ ] Pod `${CLUSTER}-ls-0` is `1/1 Running`, and its PVC is `Bound` with 10Gi
- [ ] Service `${CLUSTER}-ls-beats` has an `EXTERNAL-IP`
- [ ] Kibana lists pipeline `main` under **Logstash Pipelines**
- [ ] The Logstash log shows `Pipeline started` for `main` and no errors
- [ ] The test event is in `logs-logstash-default`
- [ ] Kibana Discover shows it through the `logs-logstash-*` data view
- [ ] A real sender (for example Filebeat) delivers events, and `filebeat test output` passes

```bash
kubectl -n ${ES_NS} get elasticsearch,kibana,logstash
kubectl -n ${ES_NS} get pod ${CLUSTER}-ls-0 -o wide
kubectl -n ${ES_NS} get pvc logstash-data-${CLUSTER}-ls-0
kubectl -n ${ES_NS} get svc ${CLUSTER}-ls-beats ${CLUSTER}-ls-api
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_data_stream/logs-logstash-default?pretty" | grep -E '"name"|"status"'
```

## Upgrading Logstash later

Logstash follows the stack version and goes last: run [03-upgrade.md](03-upgrade.md) to the end (Elasticsearch and Kibana), then upgrade Logstash. Until then, Logstash 9.3.3 keeps sending to the upgraded cluster. The operator upgrade in 03 restarts the Logstash pod once too, and with Logstash there are 5 pods to wait for in 03's Step 3.4, not 4. The pipelines stay in Kibana; nothing to redo there.

**1. Push the new image.** On the Windows computer, together with the other upgrade images: [windows-downloads.md](windows-downloads.md), "Upgrade images and chart", includes the Logstash lines. From a Linux machine instead:

```bash
docker pull --platform linux/amd64 docker.elastic.co/logstash/logstash:${NEW_VERSION}
docker save -o logstash-${NEW_VERSION}.tar docker.elastic.co/logstash/logstash:${NEW_VERSION}
```

Put the `.tar` in the same new folder as the other new images; `push-images.sh` in 03's Step 2.2 pushes it with them, as `${HARBOR}/${PROJECT}/logstash:${NEW_VERSION}`.

**2. Change the version and apply**, after 03's Step 5:

```bash
cp logstash.yaml logstash.yaml.before-upgrade
sed -i "s/9\.3\.3/${NEW_VERSION}/g" logstash.yaml
diff logstash.yaml.before-upgrade logstash.yaml    # exactly 2 lines changed: version: and image:
kubectl apply -f logstash.yaml
kubectl -n ${ES_NS} get logstash -w                # HEALTH green, VERSION = the new one; Ctrl+C
```

The pod restarts once, and senders resend what they could not deliver meanwhile.

## Troubleshooting

```bash
kubectl -n elastic-system logs sts/elastic-operator --tail=100 | grep -i logstash
kubectl -n ${ES_NS} describe pod ${CLUSTER}-ls-0                     # Events at the bottom
kubectl -n ${ES_NS} logs ${CLUSTER}-ls-0 -c logstash --tail=100
```

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `kubectl apply`: "no matches for kind Logstash" | The Logstash CRD is missing | Check 3 in "Before you start"; the operator's Helm chart installs it |
| `ImagePullBackOff` | `logstash:${ES_VERSION}` is not in Harbor, or `regcred` is missing | Compare the image in `describe pod` with Harbor; push it (Step 1) |
| Log mentions the license | The license does not include pipeline management | `_license` must say `enterprise` (check 2); redo 01 Step 2.3 |
| Log: errors about `xpack.management.elasticsearch`; `grep -cF '${ECK_ES_' logstash.yaml` prints 0 | The heredoc ran without the backslashes, so the shell blanked the three variables | Run Step 2 again exactly as written |
| `HEALTH` not green in Step 2, but the pod is `Running` and the log has no errors | Logstash may wait for its first pipeline | Create the pipeline (Step 4), then check again |
| No **Logstash Pipelines** entry in Kibana | The Kibana user lacks `logstash_admin`, or the license is not Enterprise | Log in as `elastic`; add the role to the AD mapping (Step 4) |
| Pipeline saved in Kibana, but the log never shows `Pipeline started` | An error in the pipeline text, or Logstash cannot read the pipelines | The log names the line or the error; fix the pipeline in Kibana and save |
| Log: "Cannot evaluate `${ECK_ES_SSL_CERTIFICATE_AUTHORITY}`" | The CA line was copied from an Elastic example; with plain http there is no CA | Delete the `ssl_certificate_authorities` line in Kibana, save |
| Log: "Cannot evaluate" for another `${...}` | A typo in a variable name in the Kibana pipeline | Use exactly `${ECK_ES_HOSTS}`, `${ECK_ES_USER}`, `${ECK_ES_PASSWORD}` |
| Log: "Address already in use" | Two Kibana pipelines listen on the same port | Give each pipeline its own port |
| Log: 403, "is unauthorized for user" | The pipeline writes to an index the ECK user may not write to | Use a name under `logs-*` or the other patterns in Step 7 |
| PVC stays `Pending` | Wrong `STORAGE_CLASS` | `kubectl get storageclass`; delete the Logstash object and the PVC, fix the name, apply again |
| `EXTERNAL-IP` stays `<pending>` | The Tanzu load balancer has no free IP | Ask the vSphere / NSX admin; `kubectl describe svc ${CLUSTER}-ls-beats` shows the reason |
| A sender cannot connect | Firewall between the sender and the IP, a wrong IP, or the port is in a pipeline but not in the service | From the sender: `timeout 3 bash -c "</dev/tcp/<IP>/5044" && echo open`; compare the service ports with the pipeline inputs |
| Events stop arriving; Logstash log says the queue is full | Elasticsearch is down or too slow, and 4 GB are waiting | Fix Elasticsearch first (`_cluster/health`); Logstash catches up by itself. To hold more, raise **Queue max bytes** in Kibana and the volume size in `logstash.yaml`; the volume can grow but not shrink |

## Remove Logstash

Steps 2 and 3 cannot be undone.

1. `kubectl delete -f logstash.yaml`. The pod and both services go, and the LoadBalancer IP is released. Senders start failing, so stop or repoint them first.
2. The disk stays. Delete it only when the queue is empty, or you lose the events still in it: `kubectl -n ${ES_NS} delete pvc logstash-data-${CLUSTER}-ls-0`.
3. The pipelines stay in Kibana, and the data stays in Elasticsearch. Delete what you do not need in Kibana: the pipelines under **Logstash Pipelines**, the data under **Stack Management → Index Management → Data Streams**.

## Sources

- [Elastic: Configuration for Logstash on ECK](https://www.elastic.co/docs/deploy-manage/deploy/cloud-on-k8s/configuration-logstash): `elasticsearchRefs` variables, the Logstash user's permissions (including `manage_logstash_pipelines`), `logstash-data` volume, services
- [Elastic: Centralized pipeline management](https://www.elastic.co/docs/reference/logstash/logstash-centralized-pipeline-management): the Kibana pipeline form and license
- [Elastic: Configure centralized pipeline management](https://www.elastic.co/docs/reference/logstash/configuring-centralized-pipelines): the `xpack.management` settings, pipeline ID rules and the `*` wildcard
- [ECK 3.3.2 source: `env.go`](https://github.com/elastic/cloud-on-k8s/blob/v3.3.2/pkg/controller/logstash/env.go): the CA variable exists only when Elasticsearch uses https
- [ECK 3.3.2 source: `config.go`](https://github.com/elastic/cloud-on-k8s/blob/v3.3.2/pkg/controller/logstash/config.go): API defaults
- [ECK 3.3.2 Logstash CRD](https://github.com/elastic/cloud-on-k8s/blob/v3.3.2/config/crds/v1/resources/logstash.k8s.elastic.co_logstashes.yaml): `manifests/logstash.yaml` was checked against it
- [Elastic: Logstash release notes](https://www.elastic.co/docs/release-notes/logstash)
