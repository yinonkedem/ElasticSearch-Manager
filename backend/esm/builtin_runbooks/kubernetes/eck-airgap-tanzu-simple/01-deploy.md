---
topic: Deploy a cluster
platform: kubernetes
kind: runbook
order: 1
---

# Simple runbook: Elasticsearch 9.3.3 on ECK 3.3.2 (Tanzu, air-gapped)

Written 2026-11-30. Living version: [Claude doc](https://claude.ai/artifact/NGMDRpKezdxeG5UKbotkEM).

## Before you start

This runbook builds one Elasticsearch cluster of 3 pods, where every pod has every role (master, data, ingest, ml, transform), plus one Kibana. Users reach both over plain `http://` through LoadBalancer IPs, and log in with their Active Directory accounts.

**Set these variables once** in the shell on the Linux server that has the images and `kubectl`. Every later block uses them. The values shown are fake; replace them with yours (or use [`scripts/env.example.sh`](scripts/env.example.sh)).

```bash
export HARBOR=harbor.example.local          # Harbor address
export PROJECT=elastic-images               # your existing Harbor project
export IMAGES_DIR=/data/elastic-images      # folder with the image .tar files and eck-operator-3.3.2.tgz
export ES_VERSION=9.3.3
export ES_NS=elastic                        # namespace for Elasticsearch and Kibana
export CLUSTER=es-prod                      # name of the cluster
export STORAGE_CLASS=vsan-default-policy    # from: kubectl get storageclass
export AD_DOMAIN=corp.example.com
export AD_DC=dc1.corp.example.com           # domain controller name or IP
export AD_BIND_DN='svc-elastic@corp.example.com'   # AD service account
```

**Seven quick checks**

1. **kubectl version.** Your client is 1.19.1 and the cluster is 1.32. kubectl is only supported one minor version away from the server, so get kubectl 1.31–1.33 first. On vSphere with Tanzu, download it from the Supervisor's *Kubernetes CLI Tools* page. Also run `helm version`: you need Helm 3.
2. **Files are there.**
   ```bash
   ls -lh ${IMAGES_DIR}      # 3 image archives (.tar or .tar.gz) + eck-operator-3.3.2.tgz
   ```
3. **LoadBalancer works.** On Tanzu, the load balancer usually runs outside the cluster (NSX, NSX Advanced Load Balancer/Avi or HAProxy), so you will not see its pods. You only need to know that it hands out IPs. If any service below shows an IP under `EXTERNAL-IP`, it works.
   ```bash
   kubectl get svc -A | grep LoadBalancer
   ```
4. **Storage.** Pick the StorageClass for `STORAGE_CLASS`.
   ```bash
   kubectl get storageclass
   ```
5. **Capacity.** Each of the 3 workers needs room for one Elasticsearch pod (2 CPU, 6 GiB). One of them also needs 2 GiB for Kibana.
   ```bash
   kubectl describe nodes | grep -A6 Allocatable
   ```
6. **Old leftovers.** An old ECK release must be gone. Leftover CRDs are fine; Step 2 handles them.
   ```bash
   helm list -A | grep -i elastic                 # should print nothing
   kubectl get crd | grep k8s.elastic.co           # may list old CRDs
   ```
7. **Active Directory.** You need the Enterprise license file, the AD service account's password, and the DNs of the AD groups for admins and read-only users. The cluster network must reach the domain controller on TCP 389.

**Security note:** with plain `http://` and `ldap://`, user passwords cross the network unencrypted, just as in your old setup. ECK still encrypts the traffic between the Elasticsearch pods automatically; you manage no certificates.

## Step 1 — Push the images to Harbor

One script loads every image archive in `${IMAGES_DIR}`, renames it into your one Harbor project and pushes it. The Helm chart (`.tgz`) stays in the folder; Step 2 installs it from there.

| Loaded image | Pushed to Harbor as |
| --- | --- |
| `docker.elastic.co/eck/eck-operator:3.3.2` | `${HARBOR}/${PROJECT}/eck-operator:3.3.2` |
| `docker.elastic.co/elasticsearch/elasticsearch:9.3.3` | `${HARBOR}/${PROJECT}/elasticsearch:9.3.3` |
| `docker.elastic.co/kibana/kibana:9.3.3` | `${HARBOR}/${PROJECT}/kibana:9.3.3` |

Run [`scripts/push-images.sh`](scripts/push-images.sh) with `bash scripts/push-images.sh`. It asks for your Harbor login once.

```bash
#!/usr/bin/env bash
# Load every image archive in IMAGES_DIR, retag it into ONE Harbor project, push it.
# Only *.tar and *.tar.gz are loaded, so the Helm chart (eck-operator-3.3.2.tgz) is left alone.
set -euo pipefail
: "${HARBOR:?export HARBOR first}"
: "${PROJECT:?export PROJECT first}"
: "${IMAGES_DIR:?export IMAGES_DIR first}"

docker login "$HARBOR"

shopt -s nullglob
files=("$IMAGES_DIR"/*.tar "$IMAGES_DIR"/*.tar.gz)
if [ ${#files[@]} -eq 0 ]; then echo "No .tar or .tar.gz files in $IMAGES_DIR" >&2; exit 1; fi

pushed=()
for f in "${files[@]}"; do
  echo "== Loading $f"
  out=$(docker load -i "$f"); echo "$out"
  imgs=$(printf '%s\n' "$out" | sed -n 's/^Loaded image: //p')
  if [ -z "$imgs" ]; then
    echo "WARNING: $f has no image name:tag inside (saved by ID). Tag and push it by hand." >&2
    continue
  fi
  for img in $imgs; do
    target="$HARBOR/$PROJECT/${img##*/}"      # keep only the last part: name:tag
    docker tag "$img" "$target"
    docker push "$target"
    pushed+=("$target")
  done
done

echo; echo "== Pushed to Harbor:"; printf '   %s\n' "${pushed[@]}"
```

**Check:** the script ends by listing exactly the 3 targets in the table. In the Harbor UI, the project shows 3 repositories: `eck-operator`, `elasticsearch` and `kibana`.

## Step 2 — Install the ECK operator

Helm installs the operator from the chart file in your folder and points it at your Harbor project, so every Elastic image comes from there. No values file is needed.

**2.1 Namespaces**

Tanzu clusters on Kubernetes 1.26 and later reject pods that break the "restricted" pod security level by default. `baseline` is enough for the operator. Elasticsearch needs `privileged` for its small init container that sets `vm.max_map_count` on the node.

```bash
kubectl create namespace elastic-system
kubectl create namespace ${ES_NS}
kubectl label ns elastic-system pod-security.kubernetes.io/enforce=baseline --overwrite
kubectl label ns ${ES_NS} pod-security.kubernetes.io/enforce=privileged --overwrite
```

**2.2 Pull secret for Harbor**

Kubernetes pulls from your private project with a Harbor user. Use an account whose password does not expire: if it changes, new pods cannot pull until you recreate `regcred`.

```bash
read -r  -p 'Harbor user for Kubernetes pulls: ' HARBOR_USER
read -rs -p 'Password: ' HARBOR_PW; echo
for ns in elastic-system ${ES_NS}; do
  kubectl -n $ns create secret docker-registry regcred \
    --docker-server=${HARBOR} --docker-username="$HARBOR_USER" --docker-password="$HARBOR_PW"
done
unset HARBOR_PW
```

**2.3 License**

The Active Directory login needs the Enterprise license. ECK finds it by this label and gives it to every cluster it manages.

```bash
kubectl -n elastic-system create secret generic eck-license --from-file=license.json=/path/to/license.json
kubectl -n elastic-system label secret eck-license license.k8s.elastic.co/scope=operator
```

**2.4 Install**

```bash
helm install elastic-operator ${IMAGES_DIR}/eck-operator-3.3.2.tgz -n elastic-system \
  --set image.repository=${HARBOR}/${PROJECT}/eck-operator \
  --set image.tag=3.3.2 \
  --set 'imagePullSecrets[0].name=regcred' \
  --set config.containerRegistry=${HARBOR} \
  --set config.containerRepository=${PROJECT} \
  --set telemetry.disabled=true \
  --wait --timeout 5m
```

If Helm stops with **"invalid ownership metadata"**, the CRDs from the old install are still there. Hand them to the new release, then run the same `helm install` again:

```bash
for crd in $(kubectl get crd -o name | grep k8s.elastic.co); do
  kubectl label "$crd" app.kubernetes.io/managed-by=Helm --overwrite
  kubectl annotate "$crd" meta.helm.sh/release-name=elastic-operator \
    meta.helm.sh/release-namespace=elastic-system --overwrite
done
```

**Check:**

```bash
kubectl -n elastic-system get pods                                   # elastic-operator-0   1/1   Running
kubectl -n elastic-system logs sts/elastic-operator | grep -i error  # expect nothing
```

## Step 3 — Deploy Elasticsearch

The block in 3.2 writes `elasticsearch.yaml` with your variables already filled in, then applies it. Keep the file: it is your record of the deployment. The same content is in [`manifests/elasticsearch.yaml`](manifests/elasticsearch.yaml) as a template for `envsubst`.

**3.1 AD service-account password**

Elasticsearch keeps it in its keystore, never in the YAML.

```bash
read -rs -p 'AD service account password: ' AD_BIND_PW; echo
kubectl -n ${ES_NS} create secret generic ad-bind-password \
  --from-literal=xpack.security.authc.realms.active_directory.ad1.secure_bind_password="$AD_BIND_PW"
unset AD_BIND_PW
```

**3.2 Write and apply the manifest**

```bash
cat > elasticsearch.yaml <<EOF
apiVersion: elasticsearch.k8s.elastic.co/v1
kind: Elasticsearch
metadata:
  name: ${CLUSTER}
  namespace: ${ES_NS}
spec:
  version: ${ES_VERSION}
  image: ${HARBOR}/${PROJECT}/elasticsearch:${ES_VERSION}
  volumeClaimDeletePolicy: DeleteOnScaledownOnly   # keep the data if this object is deleted by mistake
  http:
    service:
      spec:
        type: LoadBalancer                # users connect to http://<EXTERNAL-IP>:9200
    tls:
      selfSignedCertificate:
        disabled: true                    # plain http, no certificates
  secureSettings:
  - secretName: ad-bind-password          # AD service-account password -> keystore
  nodeSets:
  - name: default
    count: 3                              # no node.roles = every pod has every role
    config:
      ingest.geoip.downloader.enabled: false
      xpack.security.authc.realms.active_directory.ad1:
        order: 2
        domain_name: ${AD_DOMAIN}
        url: "ldap://${AD_DC}:389"
        bind_dn: "${AD_BIND_DN}"
    podTemplate:
      spec:
        imagePullSecrets:
        - name: regcred
        initContainers:
        - name: sysctl                    # sets vm.max_map_count on the node
          securityContext:
            privileged: true
            runAsUser: 0
          command: ['sh', '-c', 'sysctl -w vm.max_map_count=1048576']
        containers:
        - name: elasticsearch
          resources:                      # heap is set automatically to about half the memory
            requests:
              cpu: "2"
              memory: 6Gi
            limits:
              cpu: "2"
              memory: 6Gi
        affinity:
          podAntiAffinity:                # one Elasticsearch pod per worker node
            requiredDuringSchedulingIgnoredDuringExecution:
            - labelSelector:
                matchLabels:
                  elasticsearch.k8s.elastic.co/cluster-name: ${CLUSTER}
              topologyKey: kubernetes.io/hostname
    volumeClaimTemplates:
    - metadata:
        name: elasticsearch-data          # keep this exact name
      spec:
        accessModes: ["ReadWriteOnce"]
        storageClassName: ${STORAGE_CLASS}
        resources:
          requests:
            storage: 50Gi
EOF

kubectl apply -f elasticsearch.yaml
kubectl -n ${ES_NS} get elasticsearch,pods -w      # wait for HEALTH green, NODES 3, PHASE Ready; Ctrl+C
```

**3.3 Get the address and the admin password**

```bash
kubectl -n ${ES_NS} get svc ${CLUSTER}-es-http     # EXTERNAL-IP = the address users use
export ES_IP=$(kubectl -n ${ES_NS} get svc ${CLUSTER}-es-http -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
export ELASTIC_PW=$(kubectl -n ${ES_NS} get secret ${CLUSTER}-es-elastic-user -o go-template='{{.data.elastic | base64decode}}')
curl -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cluster/health?pretty"   # "status" : "green"
```

The built-in `elastic` user is the break-glass admin: it works even when AD is down. Store its password in your vault.

If your old setup had no AD service account, delete the `bind_dn` line and the `secureSettings` block, and skip 3.1. Elasticsearch then searches AD as the user who is logging in.

## Step 4 — Deploy Kibana

Kibana connects to the cluster by itself through `elasticsearchRef`. It needs no AD settings, because its login page passes the user name and password to Elasticsearch, which checks them against AD. The same content is in [`manifests/kibana.yaml`](manifests/kibana.yaml).

```bash
cat > kibana.yaml <<EOF
apiVersion: kibana.k8s.elastic.co/v1
kind: Kibana
metadata:
  name: ${CLUSTER}
  namespace: ${ES_NS}
spec:
  version: ${ES_VERSION}
  image: ${HARBOR}/${PROJECT}/kibana:${ES_VERSION}
  count: 1
  elasticsearchRef:
    name: ${CLUSTER}
  http:
    service:
      spec:
        type: LoadBalancer                # users open http://<EXTERNAL-IP>:5601
    tls:
      selfSignedCertificate:
        disabled: true                    # plain http, no certificates
  config:
    telemetry.optIn: false                # no calls to the internet
    telemetry.allowChangingOptInStatus: false
    newsfeed.enabled: false
    xpack.fleet.isAirGapped: true
  podTemplate:
    spec:
      imagePullSecrets:
      - name: regcred
      containers:
      - name: kibana
        resources:
          requests:
            cpu: 500m
            memory: 2Gi
          limits:
            memory: 2Gi
EOF

kubectl apply -f kibana.yaml
kubectl -n ${ES_NS} get kibana -w                  # wait for HEALTH green; Ctrl+C
kubectl -n ${ES_NS} get svc ${CLUSTER}-kb-http     # EXTERNAL-IP = Kibana address
```

Open `http://<Kibana EXTERNAL-IP>:5601` and log in as `elastic` with the password from 3.3.

## Step 5 — Give AD groups access

AD proves who a user is; a role mapping decides what they may do. Until a mapping exists, AD users can log in but see nothing.

**5.1 Test an AD user and read their groups**

```bash
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_license" | grep '"type"'   # must say enterprise
curl -s -u 'jdoe' "http://${ES_IP}:9200/_security/_authenticate?pretty"            # asks for jdoe's AD password
```

The answer must show `"authentication_realm" : { "name" : "ad1", ... }`. Under `metadata.ldap_groups` you see the exact group DNs to use in 5.2.

**5.2 Create the role mappings in Kibana**

Log in to Kibana as `elastic`, then open **Stack Management → Security → Role Mappings → Create role mapping**. Create one mapping per row:

| Mapping name | Roles | Rules (all must be true) |
| --- | --- | --- |
| `ad-admins` | `superuser` | `realm.name` = `ad1` and `groups` = `CN=Elastic-Admins,OU=Groups,DC=corp,DC=example,DC=com` |
| `ad-viewers` | `viewer` | `realm.name` = `ad1` and `groups` = `CN=Elastic-Viewers,OU=Groups,DC=corp,DC=example,DC=com` |

Use your real group DNs from 5.1. Other built-in roles you can pick: `editor` (read and write data and dashboards) and `kibana_admin`. Only AD security groups work; distribution groups cannot be mapped.

**5.3 Log in as an AD user**

Log out of Kibana and log in as `jdoe` (or `jdoe@corp.example.com`) with the AD password. An admin should see everything; a viewer can open dashboards but not change them.

## Step 6 — Final checks

The deployment is done when all eight boxes are ticked.

- [ ] `kubectl -n ${ES_NS} get elasticsearch` shows `HEALTH green`, `NODES 3`, `PHASE Ready`
- [ ] The 3 Elasticsearch pods run on 3 different workers (`NODE` column below)
- [ ] 3 PVCs are `Bound`, 50Gi each
- [ ] Both services have an `EXTERNAL-IP`
- [ ] `_cat/nodes` shows `cdfhilmrstw` (every role) on all 3 nodes and exactly one `*` (the elected master)
- [ ] `_license` shows `"type" : "enterprise"`
- [ ] Kibana shows `HEALTH green`
- [ ] An AD admin and an AD viewer can each log in to Kibana with the right access

```bash
kubectl -n ${ES_NS} get elasticsearch,kibana
kubectl -n ${ES_NS} get pods -o wide
kubectl -n ${ES_NS} get pvc
kubectl -n ${ES_NS} get svc ${CLUSTER}-es-http ${CLUSTER}-kb-http
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cat/nodes?v&h=name,node.role,master,heap.max"
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_license" | grep '"type"'
```

## Troubleshooting

Most problems name themselves in one of these three places:

```bash
kubectl -n elastic-system logs sts/elastic-operator --tail=100
kubectl -n ${ES_NS} describe pod ${CLUSTER}-es-default-0          # Events at the bottom
kubectl -n ${ES_NS} logs ${CLUSTER}-es-default-0 -c elasticsearch --tail=100
```

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `ImagePullBackOff` | Image name differs from Harbor, `regcred` missing, or the Harbor user lacks access to the project | Compare the image in `describe pod` with Harbor; recreate `regcred` (2.2) |
| Pods never appear; events say "violates PodSecurity" | The Tanzu "restricted" level blocks the pod | Run the two `kubectl label ns` commands in 2.1 |
| `helm install`: "invalid ownership metadata" | CRDs from the old install | Run the loop in 2.4, then install again |
| Third pod stays `Pending` | A worker lacks CPU or memory, or fewer than 3 workers are schedulable | `kubectl describe pod`; free capacity or add a worker |
| PVC stays `Pending` | Wrong `STORAGE_CLASS` | `kubectl get storageclass`; fix the name in `elasticsearch.yaml` and apply |
| `EXTERNAL-IP` stays `<pending>` | The Tanzu load balancer has no free IP, or none is set up for this cluster | Ask the vSphere / NSX admin; `kubectl describe svc` shows the reason |
| Log: "Realms [active_directory/ad1] were skipped because they are not permitted on the current license" | License not applied | Redo 2.3 and check `_license` |
| AD login fails, log shows LDAP connection errors | DNS or firewall to the domain controller on TCP 389 | Test from a pod: `kubectl -n ${ES_NS} exec ${CLUSTER}-es-default-0 -c elasticsearch -- bash -c 'timeout 3 bash -c "</dev/tcp/${AD_DC}/389" && echo open'` |
| AD login fails with "unable to bind" | Wrong `AD_BIND_DN` or service-account password | Recreate `ad-bind-password` (3.1), then restart the pods one at a time with `kubectl -n ${ES_NS} delete pod <name>` |
| AD user logs in but sees nothing | Group DN in the role mapping differs from the user's groups | Compare with `metadata.ldap_groups` from 5.1 |

## Remove everything

Remove in this order: Kibana and Elasticsearch first, then the operator. Steps 2 and 3 delete data and cannot be undone.

1. `kubectl delete -f kibana.yaml -f elasticsearch.yaml`
2. The data disks stay (because of `DeleteOnScaledownOnly`). Delete them only when you are sure: `kubectl -n ${ES_NS} delete pvc -l elasticsearch.k8s.elastic.co/cluster-name=${CLUSTER}`
3. `helm uninstall elastic-operator -n elastic-system`. The CRDs stay; a later install with the same release name takes them over.
4. Optional: `kubectl delete namespace ${ES_NS} elastic-system` (also deletes `regcred`, the license and the AD secret).

## Sources

- [Running ECK in air-gapped environments](https://www.elastic.co/docs/deploy-manage/deploy/cloud-on-k8s/air-gapped-install)
- [eck-operator Helm chart values, branch 3.3](https://github.com/elastic/cloud-on-k8s/blob/3.3/deploy/eck-operator/values.yaml)
- [Manage your license in ECK](https://www.elastic.co/docs/deploy-manage/license/manage-your-license-in-eck)
- [ECK HTTP settings (LoadBalancer, TLS)](https://www.elastic.co/docs/deploy-manage/security/k8s-https-settings)
- [ECK virtual memory](https://www.elastic.co/docs/deploy-manage/deploy/cloud-on-k8s/virtual-memory)
- [Active Directory user authentication](https://www.elastic.co/docs/deploy-manage/users-roles/cluster-or-deployment-auth/active-directory)
- [vSphere with Tanzu: Pod Security Admission for TKr 1.25 and later](https://docs.vmware.com/en/VMware-vSphere/8.0/vsphere-with-tanzu-tkg/GUID-B57DA879-89FD-4C34-8ADB-B21CB3AE67F6.html)
