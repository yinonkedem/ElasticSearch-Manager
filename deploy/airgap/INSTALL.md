# Installing ES Manager in an air-gapped network

This bundle has everything needed to run ES Manager inside a network without internet access. The
network only needs Kubernetes (for example Tanzu) and Docker. The portal runs as non-root pods that
satisfy Pod Security **"restricted"**.

## 1. What is in the bundle

| Path | Contents |
|---|---|
| `images/esm-<version>-amd64.tar` | The ES Manager image (portal, API, worker), linux/amd64 |
| `images/postgres-17-amd64.tar` | PostgreSQL 17, the portal's own database (exact digest in `images/IMAGES.txt`) |
| `helm/esm-<version>.tgz` | The Helm chart |
| `values/central.example.yaml` | Example settings to copy and edit |
| `install.sh` | Verifies, loads, pushes and installs everything |
| `tools/helm-*-linux-amd64.tar.gz` | The Helm CLI, used automatically if your host has no `helm` |
| `sbom/`, `scan/` | Software bill of materials and vulnerability scan, for your security review |
| `SHA256SUMS` | Checksums of every file |

## 2. Before you start (checklist)

- [ ] **Registry:** you know an image registry your Kubernetes cluster pulls from (usually Harbor),
      have a project for ES Manager (e.g. `harbor.example.local/esm`), and `docker login` works from
      your admin host.
- [ ] **Kubernetes access:** `kubectl get nodes` works from the admin host, and you may create a
      namespace (or one exists for you).
- [ ] **Storage:** `kubectl get storageclass` shows a default class, or you know which one to use.
      The portal needs two volumes (database 20 GiB, backups 20 GiB by default).
- [ ] **How users reach the portal:** either an ingress controller (`kubectl get ingressclass`)
      with a DNS name and a TLS certificate, or a `LoadBalancer` service (NSX / Avi in Tanzu).
- [ ] **Network rules (from milestone M1 on):** the portal pods can reach the Elasticsearch
      clusters in their zone on port 9200. Agents in isolated zones can reach the portal on 443.

## 3. Transfer and verify

Copy `esm-bundle-<version>.tar` into the network with your usual transfer process, then:

```bash
tar -xf esm-bundle-<version>.tar
cd esm-bundle-<version>
sha256sum -c SHA256SUMS        # every line must say OK
```

## 4. Install

```bash
cp values/central.example.yaml my-values.yaml   # edit: registry, ingress host + TLS, storage class
./install.sh --registry harbor.example.local/esm --namespace esm --values my-values.yaml
```

`install.sh` verifies the checksums, loads both images, pushes them to your registry, and runs
`helm upgrade --install --wait`. When it finishes it prints the notes with the next steps.

If you prefer to do it by hand, these are the same steps:

```bash
docker load -i images/esm-<version>-amd64.tar
docker load -i images/postgres-17-amd64.tar
docker tag esm:<version> harbor.example.local/esm/esm:<version> && docker push harbor.example.local/esm/esm:<version>
docker tag postgres:17   harbor.example.local/esm/postgres:17   && docker push harbor.example.local/esm/postgres:17
helm upgrade --install esm helm/esm-<version>.tgz -n esm --create-namespace \
  --set image.registry=harbor.example.local/esm --set postgresql.image.registry=harbor.example.local/esm \
  -f my-values.yaml --wait --timeout 10m
```

## 5. First sign-in

The first admin account is created automatically with a random password:

```bash
kubectl -n esm get secret esm-app -o jsonpath='{.data.ESM_BOOTSTRAP_ADMIN_PASSWORD}' | base64 -d; echo
```

Sign in as `admin` and create personal accounts under **Admin → Users**. Keep `admin` as a
break-glass account. If its password is ever lost:

```bash
kubectl -n esm exec -it deploy/esm-api -- esm create-admin --username admin
```

> **Back up the Secret `esm-app`.** Its `ESM_MASTER_KEYS` value decrypts the cluster credentials
> that ES Manager stores. Helm deliberately keeps this Secret when you uninstall.

## 6. Connect your clusters

1. **Prepare each cluster.** Create the read-only `esm_monitor` role and an `esm-monitor` user. The steps
   and the exact privileges are in `es-setup/README.md` in this bundle. Nothing ES Manager reads can change
   your data.
2. **Open the network path.** The portal's worker pods must reach each cluster's HTTP port (usually 9200)
   on the Linux servers where it runs. List two or more nodes per cluster: ES Manager fails over between them.
3. **Register the cluster.** In the portal, open **Admin → Clusters → Add cluster**. Enter the node URLs, the
   `esm-monitor` user and password, and the CA certificate, then press **Test connection**. The result shows
   the version, the license and which features the account allows. Then save. The first collection runs
   within a minute.
4. **Turn on history (charts).** Pick a cluster running Elasticsearch 8.7 or newer that the portal can reach.
   Create the `esm_telemetry_writer` role (`es-setup/esm_telemetry_writer-role.json`) and a user for it. Then
   set it in **Admin → Telemetry store**. The portal creates its own `esm-*` data streams and lifecycle
   policy there.

If your internal CA certificates are older and **Test connection** reports a strict-check problem (for
example "Missing Authority Key Identifier"), choose certificate checking **Relaxed**. To trust your
organization's CA for every cluster at once, set the Helm value `caBundle.pem` instead of uploading the CA per
cluster.

## 7. Upgrade

Transfer the new bundle and run the same `install.sh` command. Each pod applies database migrations
before it starts. A database lock makes sure only one pod migrates at a time.

## 8. Backups and restore

A sidecar in the database pod writes a daily `pg_dump` (02:30 UTC by default, 14 days kept) to its
own volume. To take a backup now:

```bash
kubectl -n esm exec esm-postgresql-0 -c backup -- sh /scripts/backup.sh now
kubectl -n esm exec esm-postgresql-0 -c backup -- ls -lh /backups
```

To restore a backup (this replaces the current data):

```bash
kubectl -n esm scale deploy/esm-api deploy/esm-worker --replicas=0
kubectl -n esm exec esm-postgresql-0 -c backup -- \
  sh -c 'pg_restore --clean --if-exists -d "$PGDATABASE" /backups/esm-<timestamp>.dump'
kubectl -n esm scale deploy/esm-api --replicas=2
kubectl -n esm scale deploy/esm-worker --replicas=1
```

The backup container already has the connection settings (`PGHOST`, `PGUSER`, `PGPASSWORD`,
`PGDATABASE`), so no password needs to be typed.

## 9. Uninstall

```bash
helm -n esm uninstall esm
```

These are kept on purpose: the volumes (`data-esm-postgresql-0`, `backups-esm-postgresql-0`) and the
Secret `esm-app`. Delete them with `kubectl` only if you really want to remove all data.

## 10. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Pods stuck in `ImagePullBackOff` | Wrong `--registry`, or the project is private: create a pull secret and set `imagePullSecrets` |
| `violates PodSecurity "restricted"` | Should not happen with this chart. Make sure you did not override `podSecurityContext` or `containerSecurityContext` |
| PVC stays `Pending` | No default storage class: set `postgresql.storageClass` (and `postgresql.backup.storageClass`) |
| `/readyz` returns 503 "schema" | Migrations did not run: check the `migrate` init container with `kubectl -n esm logs deploy/esm-api -c migrate` |
| A cluster shows "unreachable" | The worker pods cannot open the node URLs: check the firewall between Tanzu and the Linux servers |
| A cluster shows "credentials rejected" | Wrong password, or the user was changed on the cluster: edit the cluster and enter it again |
| Some features are missing for a cluster | The account lacks a privilege: the cluster's Overview lists which one; see `es-setup/README.md` |
| See exactly what one collection does | `kubectl -n esm exec deploy/esm-worker -- esm collect-once --cluster <short name>` |
| Sign-in works but you are logged out at once | Users reach the portal over plain HTTP while `config.secureCookies=true`: enable TLS on the ingress |
