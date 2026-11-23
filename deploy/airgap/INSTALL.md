# Installing ES Manager in air-gapped networks

Install **one ES Manager portal in each environment** (dev, test, prod and any you add later). Each portal
runs on that environment's Kubernetes (for example Tanzu), inside its network, and shows the Elasticsearch
clusters of that environment. The portals are independent: nothing crosses between networks.

Every environment uses the same bundle. Only the values file differs: the environment's name and color
(shown on every page, so nobody confuses production with test), its web address and its storage.

The portal runs as non-root pods that satisfy Pod Security **"restricted"**.

## 1. What is in the bundle

| Path | Contents |
|---|---|
| `README.md` | Start here: how ES Manager is built, what it connects to, installing, connecting clusters, using it |
| `images/esm-<version>-amd64.tar` | The ES Manager image (portal, API, worker), linux/amd64 |
| `images/postgres-17-amd64.tar` | PostgreSQL 17, the portal's own database (exact digest in `images/IMAGES.txt`) |
| `helm/esm-<version>.tgz` | The Helm chart |
| `values/portal.example.yaml` | Example settings: copy and edit once per environment |
| `install.sh` | Verifies, loads, pushes and installs everything |
| `es-setup/` | The read-only roles to create on each cluster, with instructions |
| `tools/helm-*-linux-amd64.tar.gz` | The Helm CLI, used automatically if your host has no `helm` |
| `tools/es_index_report.py` | The cluster report as a script, for hosts without the portal (Python 3.6+) |
| `docs/` | This guide, the user and operations guides, the release notes, and the help articles (`docs/help`) |
| `sbom/`, `scan/` | Software bill of materials and vulnerability scan, for your security review |
| `SHA256SUMS` | Checksums of every file |

## 2. Before you start (checklist, in each environment)

- [ ] **Registry:** you know an image registry this environment's Kubernetes pulls from (usually Harbor),
      have a project for ES Manager (e.g. `harbor.example.local/esm`), and `docker login` works from
      your admin host.
- [ ] **Kubernetes access:** `kubectl get nodes` works from the admin host, and you may create a
      namespace (or one exists for you).
- [ ] **Storage:** `kubectl get storageclass` shows a default class, or you know which one to use.
      The portal needs two volumes (database 20 GiB, backups 20 GiB by default).
- [ ] **How users reach the portal:** either an ingress controller (`kubectl get ingressclass`)
      with a DNS name and a TLS certificate, or a `LoadBalancer` service (NSX / Avi in Tanzu).
- [ ] **Network rules:** the portal pods can reach this environment's Elasticsearch clusters on
      their HTTP port (usually 9200), on the Linux servers where they run.
- [ ] **Sign-in with AD, optional:** a read-only service account in AD, the portal pods may reach the
      domain controllers on port 636 (LDAPS), and the CA certificate that signed their certificates.
- [ ] **History (charts), optional:** one cluster in this environment running Elasticsearch 8.7 or newer,
      where the portal may keep its own `esm-*` data streams: full detail for 30 days, then one point
      per hour until day 400. Without it, everything works except the charts.

## 3. Transfer and verify

Copy `esm-bundle-<version>.tar` into the environment's network with your usual transfer process, then:

```bash
tar -xf esm-bundle-<version>.tar
cd esm-bundle-<version>
sha256sum -c SHA256SUMS        # every line must say OK
```

## 4. Install

Make a values file for this environment and install:

```bash
cp values/portal.example.yaml prod.yaml   # edit: portal name and color, registry, ingress host + TLS, storage
./install.sh --registry harbor.example.local/esm --namespace esm --values prod.yaml
```

The first lines of the values file say which environment this portal manages:

| Environment | `portal.environment` | `portal.name` | `portal.color` (keep the quotes) |
|---|---|---|---|
| Production | `prod` | `Production` | `"#b42318"` (red) |
| Test | `test` | `Test` | `"#b54708"` (orange) |
| Development | `dev` | `Development` | `"#175cd3"` (blue) |

A new environment needs no change in ES Manager: choose a short name, a display name and a color, and
install the same bundle there.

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
  -f prod.yaml --wait --timeout 10m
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

Each environment's portal has its own accounts, its own random admin password and its own encryption key.

**Links between the portals.** The portals never connect to each other, but each can show links to the others
at the top of every page. Once every environment's portal is installed, list their addresses in each portal
under **Admin → Environments → Portals of the other environments** (name, address, banner color). The same
list can go in every portal: a portal leaves its own address out. A link is only a web address for the browser;
it opens where people's browsers can reach that portal.

> **Back up the Secret `esm-app` of every environment.** Its `ESM_MASTER_KEYS` value decrypts the cluster
> credentials that the portal stores. Helm deliberately keeps this Secret when you uninstall.

## 6. Sign-in with Active Directory (optional)

People can sign in with their AD account. Their AD groups decide their portal role, and the projects they
belong to. The portal connects over **LDAPS** only, with a read-only service account, and never writes to AD.

1. **Create a service account** in AD, for example `svc-esm`: an ordinary user with no admin rights (it only
   searches users and groups), and a password that does not expire (or that you renew in the portal).
2. **Open the network path** from the portal's API pods to two or more domain controllers on port 636.
3. In the portal, open **Admin → Directory (AD)**, signed in as the local `admin`:
   - LDAPS addresses: `ldaps://dc01.example.local:636`, `ldaps://dc02.example.local:636` (tried in order).
   - Service account: its DN (`CN=svc-esm,OU=Service Accounts,DC=example,DC=local`) or `svc-esm@example.local`,
     and its password (stored encrypted, like the cluster passwords).
   - Search users under: your domain, e.g. `DC=example,DC=local`. The AD defaults (`sAMAccountName`, nested
     groups) need no change.
   - CA certificate: the CA that signed the domain controllers' certificates, or leave it empty to use the
     organization CA bundle (Helm value `caBundle`).
4. **Map your DBA team's group to admin** under "Portal roles from AD groups" (and other groups to viewer if
   you like). Type to search AD, or paste a group name or DN.
5. **Give each project its AD groups**: Projects → a project → Edit → AD groups. Members of those groups become
   developers of that project when they sign in; memberships follow AD at every sign-in.
6. Press **Test** with a user name (and password): every step shows a check mark, with the groups found and the
   role and projects the user would get. Then turn on "Sign-in with AD" and **Save**.

Someone in no mapped group and no project group cannot sign in. Changes in AD apply at the next sign-in; a user
removed from every group also loses their open sessions when they next try. Keep the local `admin`: it signs
in even when AD is unreachable, and an AD account can never take over a local account's name.

## 7. Connect this environment's clusters

1. **Prepare each cluster.** Create the read-only `esm_monitor` role and an `esm-monitor` user. The steps
   and the exact privileges are in `es-setup/README.md` in this bundle. Nothing ES Manager reads can change
   your data.
2. **Open the network path.** The portal's worker pods must reach each cluster's HTTP port (usually 9200)
   on the Linux servers where it runs. List two or more nodes per cluster: ES Manager fails over between them.
3. **Register the cluster.** In the portal, open **Admin → Clusters → Add cluster**. Enter the node URLs, the
   `esm-monitor` user and password, and the CA certificate, then press **Test connection**. The result shows
   the version, the license and which features the account allows. Then save. The first collection runs
   within a minute.
4. **Turn on history (charts).** On the cluster chosen in the checklist, create the `esm_telemetry_writer`
   role (`es-setup/esm_telemetry_writer-role.json`) and a user for it. Then set it in
   **Admin → Telemetry store**. The portal creates its own `esm-*` data streams and lifecycle policy there.

Two extras are optional, and off until you enable them (`es-setup/README.md`, sections 3 and 4):

- **Disk usage per field:** add the role `esm_disk_usage` to the `esm-monitor` user.
- **Sample documents:** set the Helm value `config.sampleViewer: true` for this environment's portal. Admins
  can then look at a few documents of an index, with an account that may read it, entered each time or saved
  per cluster. Documents are never stored, and every view is recorded in the portal audit log.

**Requests from teams** need no setup. Anyone with the developer role can ask for Elasticsearch in this
portal, so map a broad AD group (for example all developers) to developer. To set up an approved request, an
admin enters an admin account for that one apply (never stored), or downloads the plan as a script and runs it;
either way the portal then checks the cluster with its read-only account (`es-setup/README.md`, section 5).

If your internal CA certificates are older and **Test connection** reports a strict-check problem (for
example "Missing Authority Key Identifier"), choose certificate checking **Relaxed**. To trust your
organization's CA for every cluster at once, set the Helm value `caBundle.pem` instead of uploading the CA per
cluster.

**Who did what** needs the clusters' security audit logs in a data stream of this network (Platinum audit
logging, shipped by Filebeat or Elastic Agent from your Elastic distribution; the bundle does not include
Filebeat). `es-setup/README.md`, section 7, has the settings, a Filebeat configuration and the roles. Then
connect the stream in **Admin → Audit logs**; the telemetry store must be set up first.

**Advisor and reports** need no setup: they use what the portal already collects. To be told about new
findings, set up **Admin → Notifications**: a webhook of your chat server (Mattermost, Rocket.Chat or anything
that takes `{"text": ...}`) and/or an SMTP relay of this network. Add the portal's own address there so messages
link back to it. Thresholds and which checks run where are under **Advisor → Rules**.

## 8. Upgrade

Transfer the new bundle into each environment and run the same `install.sh` command there, with that
environment's values file. Each pod applies database migrations before it starts. A database lock makes
sure only one pod migrates at a time.

## 9. How long history is kept

Once a day the portal removes history that is past its retention, so the database stays small:

| What | Kept for | Helm value |
|---|---|---|
| Indices, templates and other objects that no longer exist in the cluster | 30 days | `config.retention.deletedObjectsDays` |
| The change timeline (Activity) | 400 days | `config.retention.changeEventsDays` |
| Sign-ins and admin actions in the portal | 730 days | `config.retention.portalAuditDays` |
| Charts (in the telemetry store): full detail, then hourly | 30 days, then up to 400 days | (lifecycle policy `esm-metrics`) |

Deleting an index never deletes the record that it was deleted: that stays in the timeline. To run the
cleanup now: `kubectl -n esm exec deploy/esm-worker -- esm housekeeping`.

## 10. Backups and restore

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

## 11. Uninstall

```bash
helm -n esm uninstall esm
```

These are kept on purpose: the volumes (`data-esm-postgresql-0`, `backups-esm-postgresql-0`) and the
Secret `esm-app`. Delete them with `kubectl` only if you really want to remove all data.

## 12. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Pods stuck in `ImagePullBackOff` | Wrong `--registry`, or the project is private: create a pull secret and set `imagePullSecrets` |
| `violates PodSecurity "restricted"` | Should not happen with this chart. Make sure you did not override `podSecurityContext` or `containerSecurityContext` |
| PVC stays `Pending` | No default storage class: set `postgresql.storageClass` (and `postgresql.backup.storageClass`) |
| `/readyz` returns 503 "schema" | Migrations did not run: check the `migrate` init container with `kubectl -n esm logs deploy/esm-api -c migrate` |
| The pages show no environment name, or a gray bar | `portal.environment`, `portal.name` and `portal.color` are not set. The color needs quotes: `color: "#b42318"` (without them YAML treats `#` as a comment) |
| A cluster shows "unreachable" | The worker pods cannot open the node URLs: check the firewall between Kubernetes and the Linux servers |
| A cluster shows "credentials rejected" | Wrong password, or the user was changed on the cluster: edit the cluster and enter it again |
| Some features are missing for a cluster | The account lacks a privilege: the cluster's Overview lists which one; see `es-setup/README.md` |
| See exactly what one collection does | `kubectl -n esm exec deploy/esm-worker -- esm collect-once --cluster <short name>` |
| AD sign-in: "certificate is not trusted" | Load the CA that signed the domain controllers' certificates in Admin → Directory (AD), or set `caBundle`. For an older internal CA, try certificate checking "Relaxed" |
| AD sign-in: "No domain controller answered" | The API pods cannot reach port 636 of the listed domain controllers: check the addresses and the firewall |
| AD sign-in: "not in an AD group that may use ES Manager" | Map one of the user's groups to a role, or add it to their project's AD groups. Admin → Directory (AD) → Test shows the user's groups |
| Sign-in works but you are logged out at once | Users reach the portal over plain HTTP while `config.secureCookies=true`: enable TLS on the ingress |
