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
- [ ] **The database:** your own PostgreSQL in this environment, for example a Tanzu Postgres instance
      ([Your own PostgreSQL](#your-own-postgresql-tanzu-postgres)), or the bundled one. The bundled one needs
      a storage class for two volumes (database 20 GiB, backups 20 GiB by default): `kubectl get storageclass`
      shows a default class, or you know which one to use.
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

### Your own PostgreSQL (Tanzu Postgres)

The chart installs a PostgreSQL for the portal unless you give it yours. The portal needs one database where its
user may create tables (it creates and upgrades them itself): no extension, no superuser, and about 50
connections at most. It is tested with PostgreSQL 17 and uses nothing specific to a version.

With Tanzu Postgres (VMware Tanzu for Postgres on Kubernetes), the simplest is **an instance of its own, in the
portal's namespace**: the operator makes the database, its users, the Secret with their passwords, high
availability and backups, and the portal reads that Secret directly.

1. **Create the instance** in the namespace you install ES Manager in (`esm`):

   ```yaml
   apiVersion: sql.tanzu.vmware.com/v1
   kind: Postgres
   metadata:
     name: esm-postgres
     namespace: esm
   spec:
     postgresVersion:
       name: <a PostgresVersion of yours>       # kubectl get postgresversion
     storageClassName: <your storage class>
     storageSize: 20Gi
     seccompProfile:
       type: RuntimeDefault
     highAvailability:
       enabled: true                             # optional: a standby that takes over
     pgConfig:
       dbname: esm
       appUser: esm                              # the portal's user: creates and changes its tables
     certificateSecretName: esm-postgres-tls     # optional: TLS with your certificate (step 3)
     replicationCertificateSecretName: esm-postgres-replication-tls   # needed with certificateSecretName
     backupLocation:
       name: <your PostgresBackupLocation>       # optional: where backups go (step 4)
   ```

   `kubectl apply -f esm-postgres.yaml`, then wait until `kubectl -n esm get postgres esm-postgres` says it is
   running. The operator makes the Secret `esm-postgres-app-user-db-secret` (`host`, `port`, `database`,
   `username`, `password`) and the service `esm-postgres`, which always leads to the primary.

2. **In the values file**, use it instead of the bundled database:

   ```yaml
   postgresql:
     bundled: false
   externalDatabase:
     existingSecret: esm-postgres-app-user-db-secret
   ```

3. **TLS** (recommended). To have the portal check the instance's certificate, give the instance one from your
   organization's CA that names its service (`esm-postgres`, `esm-postgres.esm.svc` and
   `esm-postgres.esm.svc.cluster.local`): a Secret with `ca.crt`, `tls.crt` and `tls.key`, named in
   `spec.certificateSecretName` (Tanzu Postgres 4.1 and later also needs one for replication). Then:

   ```yaml
   externalDatabase:
     sslMode: verify-full          # the certificate is signed by the CA and names the service
     caSecret: esm-postgres-tls    # the CA is its ca.crt
   ```

   Use `verify-ca` when the certificate does not name the service: the CA is still checked. Without a
   certificate of yours, leave `sslMode` empty (the connection is encrypted when the instance offers TLS, but
   the certificate is not checked), or `require` to refuse an unencrypted one.

4. **Backups.** The bundled daily `pg_dump` is not installed: back the instance up with the operator, to an
   S3-compatible store of your network (for example MinIO) set in a `PostgresBackupLocation`:

   ```yaml
   apiVersion: sql.tanzu.vmware.com/v1
   kind: PostgresBackupSchedule
   metadata:
     name: esm-postgres-daily
     namespace: esm
   spec:
     backupTemplate:
       spec:
         sourceInstance:
           name: esm-postgres
         type: full
     schedule: "30 2 * * *"
   ```

   A `PostgresRestore` brings a backup back (also to a point in time). Keep the Secret `esm-app` with the
   backups: its master key decrypts the cluster credentials stored in the database.

**An instance you already have** (in another namespace, or shared with other applications) works too. On its
primary, as the superuser, create the database and the user:

```bash
kubectl -n <its namespace> exec -it <instance>-0 -c pg-container -- psql   # with high availability: the primary
```

```sql
CREATE ROLE esm LOGIN PASSWORD '<a strong password>';
CREATE DATABASE esm OWNER esm ENCODING 'UTF8' TEMPLATE template0;
```

Then give the portal a Secret in its own namespace, with the same keys as the operator's (Kubernetes reads a
Secret only from the pod's namespace). The host is the instance's service in its namespace, which leads to the
primary; not `<instance>-read-only`:

```bash
kubectl -n esm create secret generic esm-database \
  --from-literal=host=<instance>.<its namespace>.svc.cluster.local --from-literal=port=5432 \
  --from-literal=database=esm --from-literal=username=esm --from-literal=password='<a strong password>'
```

and `externalDatabase.existingSecret: esm-database` in the values file, with TLS as in step 3. If that namespace
limits what may connect to its pods, allow the portal's namespace on port 5432. Back it up with the operator, as
in step 4.

Any other PostgreSQL works the same way: a Secret with those five keys, or `externalDatabase.host`,
`externalDatabase.password`... in the values file (the password is then kept in the Secret `esm-app`), or one
address in `externalDatabase.url` (`postgresql://esm:<password>@host:5432/esm`). Do not put a PgBouncer in
transaction mode between them: the portal keeps a session lock to choose its leading worker.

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

Transfer the new bundle into each environment, take a backup (the bundled database's, section 10, or your
PostgreSQL's), and run the same `install.sh` command there, with that environment's values file. Each pod applies database migrations before it starts. A database lock makes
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

With your own PostgreSQL, its operator backs it up ([Your own PostgreSQL](#your-own-postgresql-tanzu-postgres),
step 4); keep the Secret `esm-app` with those backups. The rest of this section is about the bundled database.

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

These are kept on purpose: the volumes of the bundled database (`data-esm-postgresql-0`,
`backups-esm-postgresql-0`) and the Secret `esm-app`. Delete them with `kubectl` only if you really want to remove
all data. Your own PostgreSQL is yours: uninstalling the portal does not touch it.

## 12. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| Pods stuck in `ImagePullBackOff` | Wrong `--registry`, or the project is private: create a pull secret and set `imagePullSecrets` |
| `violates PodSecurity "restricted"` | Should not happen with this chart. Make sure you did not override `podSecurityContext` or `containerSecurityContext` |
| PVC stays `Pending` | No default storage class: set `postgresql.storageClass` (and `postgresql.backup.storageClass`) |
| `/readyz` returns 503 "schema" | Migrations did not run: check the `migrate` init container with `kubectl -n esm logs deploy/esm-api -c migrate` |
| Pods wait in `Init` with "waiting_for_database" | The portal cannot reach your PostgreSQL: check `externalDatabase` (host, port), that the instance runs, and that its namespace accepts connections from the portal's |
| `password authentication failed for user "esm"` | The password in the Secret is not the user's: with Tanzu Postgres, use the operator's `<instance>-app-user-db-secret` as it is |
| `no pg_hba.conf entry ... no encryption` | The instance accepts only TLS: set `externalDatabase.sslMode: require` (or `verify-ca` / `verify-full` with its CA) |
| `certificate verify failed` | `externalDatabase.caSecret` does not hold the CA that signed the instance's certificate; or, with `verify-full`, the certificate does not name the host the portal uses: use `verify-ca`, or a certificate that names the service |
| `permission denied for schema public` | The portal's user may not create tables in the database: make it the database's owner (or `GRANT CREATE ON SCHEMA public`) |
| `could not translate host name` | The host in the Secret is a short service name of another namespace: use `<instance>.<namespace>.svc.cluster.local` |
| `too many clients already` | The portal opens up to about 50 connections: raise `max_connections`, or give it room |
| The pages show no environment name, or a gray bar | `portal.environment`, `portal.name` and `portal.color` are not set. The color needs quotes: `color: "#b42318"` (without them YAML treats `#` as a comment) |
| A cluster shows "unreachable" | The worker pods cannot open the node URLs: check the firewall between Kubernetes and the Linux servers |
| A cluster shows "credentials rejected" | Wrong password, or the user was changed on the cluster: edit the cluster and enter it again |
| Some features are missing for a cluster | The account lacks a privilege: the cluster's Overview lists which one; see `es-setup/README.md` |
| See exactly what one collection does | `kubectl -n esm exec deploy/esm-worker -- esm collect-once --cluster <short name>` |
| AD sign-in: "certificate is not trusted" | Load the CA that signed the domain controllers' certificates in Admin → Directory (AD), or set `caBundle`. For an older internal CA, try certificate checking "Relaxed" |
| AD sign-in: "No domain controller answered" | The API pods cannot reach port 636 of the listed domain controllers: check the addresses and the firewall |
| AD sign-in: "not in an AD group that may use ES Manager" | Map one of the user's groups to a role, or add it to their project's AD groups. Admin → Directory (AD) → Test shows the user's groups |
| Sign-in works but you are logged out at once | Users reach the portal over plain HTTP while `config.secureCookies=true`: enable TLS on the ingress |
