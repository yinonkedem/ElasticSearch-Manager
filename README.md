# ES Manager

ES Manager is a web portal for the DBA team that runs Elasticsearch in air-gapped networks. In each environment
(dev, test, prod...) it shows every Elasticsearch cluster, the data in them and who uses them. It takes the teams'
requests for new data and turns them into a best-practice setup. It checks the clusters against best practices,
and it keeps the team's guides and runbooks. It reads the clusters with a read-only account, and it needs nothing
from the internet.

This README is the whole picture: how ES Manager is built, what it connects to, what to prepare, how to install it
in each environment, how to connect your clusters, and how to use it. Each part points to the detailed guide.

1. [What it does](#what-it-does)
2. [How it is built](#how-it-is-built)
3. [What it connects to, and what not](#what-it-connects-to-and-what-not)
4. [The portal's database](#the-portals-database)
5. [Before you install](#before-you-install)
6. [Install a portal](#install-a-portal)
7. [Connect your Elasticsearch clusters](#connect-your-elasticsearch-clusters)
8. [Finish the setup](#finish-the-setup)
9. [Using it](#using-it)
10. [Running it](#running-it)
11. [Security in short](#security-in-short)
12. [Where things are](#where-things-are)

## What it does

- **Fleet:** health, versions, licenses, nodes, disk and shards of every cluster in the environment.
- **Cluster report:** every index of a cluster by system and pattern, with its project, storage per month and
  the disk left before the watermark; **Scan now**, and the whole report as one HTML page.
- **Data catalog:** every index pattern and data stream, its type (standard, logsdb, time series, lookup), its
  mapping and fields, their history and conflicts, and a search across all fields.
- **Projects:** which team owns which index patterns, the patterns nobody owns (with suggested owners), and a
  report of everything a project has.
- **Requests:** a team asks for Elasticsearch; ES Manager sizes it and recommends a setup; the DBA team reviews,
  approves and sets it up (one click, or a script), and the team gets its own usage guide.
- **Activity:** every change in the clusters, and who made it, from the clusters' security audit logs.
- **Advisor and reports:** about 40 best-practice checks with ready fixes; disk capacity forecasts, growth,
  usage by project, request turnaround.
- **Guides, runbooks and automations:** guides for the teams and runbooks for the DBA team (a visual editor
  like a word processor, or Markdown; Word files import), and changes made from a few fields with a dry run.
- **Runbooks from git:** the DBA team's runbooks, scripts and templates from their git repository, by topic with
  an option per platform (VMs, Kubernetes), with your values filled in every command. They come with ES Manager
  (a new portal starts with them, an upgrade offers what is new), and a .zip of the repository brings newer ones.
- **Troubleshooting:** the common Elasticsearch problems (a node whose service stopped, red or yellow, a full
  disk, heap, CPU, rejections, lifecycle errors, too many fields or shards, snapshots), where the last scans found
  them, that cluster's commands for Kibana Dev Tools and the servers, and fixes to apply with a dry run first.
- **Hebrew and English, light and dark,** chosen by each person; **help** for every page, with tours.

## How it is built

**One portal per environment.** You install one ES Manager portal in each environment, on that environment's
Kubernetes (Tanzu), inside its network. Each portal sees only its own environment's clusters. The portals never
connect to each other. Each portal shows links to the other portals at the top of every page, and the browser
opens them.

```
       dev network                  test network                 prod network
 ┌──────────────────────┐    ┌──────────────────────┐    ┌──────────────────────┐
 │ ES Manager (dev)     │    │ ES Manager (test)    │    │ ES Manager (prod)    │
 │ the dev clusters     │    │ the test clusters    │    │ the prod clusters    │
 └──────────────────────┘    └──────────────────────┘    └──────────────────────┘
      Nothing crosses between the networks. The links at the top of every page
      only open another portal in the browser.
```

**Inside one environment:**

```
 people's browsers
        │  HTTPS (443)
        ▼
 Ingress, or a LoadBalancer service
        │  port 8080
 ┌──────▼──────────────── Kubernetes namespace "esm" ────────────────────────────┐
 │ esm-api          2 pods   the web pages and the REST API                      │
 │ esm-worker       1 pod    collects the clusters, reads the audit logs,        │
 │                           runs the advisor, checks setups, cleans up daily    │
 └──────┬──────────────────┬──────────────────────┬───────────────────┬──────────┘
        │ 5432             │ HTTPS (9200)         │ HTTPS (9200)      │ LDAPS (636)
        ▼                  ▼                      ▼                   ▼
 the portal's        this environment's     one cluster that     Active Directory
 PostgreSQL: yours   Elasticsearch          keeps the history    (optional)
 (for example        clusters (a read-      (optional): the
 Tanzu Postgres)     only account)          esm-* data streams
```

The API and the worker are the same image (`esm`), run with different commands: the only image in the bundle.
The database is your PostgreSQL (for example a Tanzu Postgres instance): the portal connects to it and installs
none. Before the pods start, an init container brings the database up to the installed version, so an upgrade
needs no manual migration step.

**What is kept where:**

| Where | What |
|---|---|
| Your PostgreSQL | What the portal knows: clusters and their current state, indices and index patterns, mapping history, the change timeline, projects and owners, requests, advisor findings, guides and runbooks, users and settings, and the portal's own record of sign-ins and admin actions |
| An Elasticsearch telemetry store (optional: one cluster of the environment) | History for the charts: cluster, node and index metrics (full detail for 30 days, then one point an hour up to 400 days), and "who did what" from the audit logs. The portal creates its own `esm-*` data streams |
| Your clusters | Nothing, unless an admin applies an approved request or an automation |

**What the worker reads, and when.** Only metadata: ES Manager never reads documents. By default it reads a
cluster **on demand**, to keep the load on the clusters low: when someone presses a **Scan** button on the
cluster's page, one button per part (health, nodes, indices, templates and settings, security, components, field
usage, audit logs) or **Scan everything**. A scan runs its parts one after another.

| What | When (on demand, the default) | When (`config.collection: automatic`) |
|---|---|---|
| Cluster health | every 5 minutes, and on **Health** | every 30 seconds |
| Version, nodes and what the account may read | when the worker starts, and on **Nodes** | every 10 minutes |
| Nodes' load and disk | on **Nodes** | every minute |
| Indices and sizes; mappings, settings, aliases, lifecycle | on **Indices** | 5 minutes; 10 minutes |
| Templates, policies, pipelines, snapshots; users, roles, API keys | on **Templates and settings**; on **Security** | 15 minutes |
| Logstash, Beats, Kibana, LLMs and models (Components) | on **Components** | every hour |
| Audit log streams (who did what) | on **Audit logs** | 1 minute |
| Setups that wait to be checked (approved requests run as a script) | on **Check the cluster** | 5 minutes |
| Advisor checks, then notifications (reads only what the portal stored) | on **Check now** (Advisor page) | 15 minutes, and on **Check now** |
| Cleanup of history past its retention (in PostgreSQL) | daily | daily |

On demand, a cluster's page shows it as it was at its last scan: each button says when it last ran and who
pressed it.

## What it connects to, and what not

| From | To | Port | What for | Needed? |
|---|---|---|---|---|
| People's browsers | The portal (ingress or load balancer) | 443 | Using the portal | Yes |
| The portal's pods | Your PostgreSQL (for example the Tanzu Postgres instance's service) | 5432 | The portal's database | Yes |
| The portal's pods | Each cluster's nodes | 9200 (HTTPS) | Reading metadata; applying approved setups | Yes |
| The portal's pods | The telemetry cluster | 9200 (HTTPS) | Keeping and showing history | For charts and "who did what" |
| The portal's pods | The domain controllers | 636 (LDAPS) | Sign-in with AD accounts | For AD sign-in |
| The portal's pods | Your mail relay, your chat server's webhook | Your SMTP port, 443 | Messages about new findings | If you turn them on |
| The portal | The internet | | Never | |
| The portal | The other environments' portals | | Never | |

"The portal's pods" means the API and worker pods. The chart can limit where they connect to the destinations
above (`networkPolicy.egressTo` in the values).

## The portal's database

The portal keeps what it knows in **your PostgreSQL**: ES Manager installs no database, it connects to the one
you give it. It needs one database, where its user creates and upgrades its own tables, no extension and no
superuser, and it opens about 50 connections at most.

With **Tanzu Postgres**, create an instance for the portal in its namespace (`kind: Postgres` with
`pgConfig.dbname: esm` and `pgConfig.appUser: esm`), and point the portal at the Secret the operator makes for it:

```yaml
postgresql:
  existingSecret: esm-postgres-app-user-db-secret   # host, port, database, username, password
  sslMode: verify-full                              # with a certificate of yours on the instance
  caSecret: esm-postgres-tls                        # its CA
```

The operator also takes care of high availability and backups. An instance you already have works too: a
database and a user for the portal, and a Secret with the same keys. Step by step, with TLS, backups and
troubleshooting: [INSTALL.md, The database](deploy/airgap/INSTALL.md#the-database-your-postgresql).

The portal's encryption key is generated at install, in the Secret `esm-app`. Keep a copy of it with the
database's backups: the credentials stored in the database are useless without it.

Besides PostgreSQL:

- **A telemetry store:** one Elasticsearch cluster of the environment, version 8.7 or newer, where the portal
  keeps its history. You can use a cluster you already run; the portal writes only its own `esm-*` data streams
  there. It is optional, but without it there are no charts and no "who did what"
  ([step 5 below](#connect-your-elasticsearch-clusters)).

Your Elasticsearch clusters are not databases you connect *for* the portal: they are what it manages. You
register each one in the portal ([section 7](#connect-your-elasticsearch-clusters)).

## Before you install

Check these in each environment:

- [ ] **An admin host** inside the environment: Linux, with `docker` logged in to your registry, and `kubectl`
      access to the environment's Kubernetes. `helm` is optional (the bundle has it).
- [ ] **A registry** the environment's Kubernetes pulls from (usually Harbor), with a project for ES Manager.
- [ ] **A namespace** you may use (default `esm`). Pod Security "restricted" is fine: the chart complies.
- [ ] **The database:** your PostgreSQL, for example a Tanzu Postgres instance for the portal
      ([above](#the-portals-database)).
- [ ] **An address for people:** an ingress controller with a DNS name and a TLS certificate (recommended), or a
      `LoadBalancer` service (NSX or Avi in Tanzu).
- [ ] **Firewall rules:** from the address the portal's pods connect out from (the Kubernetes nodes, or with NSX
      the namespace's egress address) to each cluster's nodes on 9200, and to the domain controllers on 636, the
      mail relay and the chat server if you use them.
- [ ] **CA certificates (PEM):** the CA that signed your clusters' HTTPS certificates, and the one that signed
      the domain controllers' certificates, if it differs.
- [ ] **Optional:** an AD service account (it only searches users and groups), and a cluster for the
      telemetry store.

Together the pods ask for about 0.4 CPU and 1 GiB of memory (`values.yaml` lists each pod's requests and limits).

## Install a portal

You bring one file into the environment: `esm-bundle-<version>.tar`, built outside the air-gap
([building a release](docs/DEVELOPMENT.md#delivery-into-the-air-gap)). It holds the image (linux/amd64), the
Helm chart, the install script, an example values file, the files to prepare the clusters, the documents, and a
software bill of materials and vulnerability scan for your security review.

Building on Windows with Docker Desktop from the GitHub zip, with no ingress and no certificates at first:
[INSTALL-FROM-WINDOWS.md](docs/INSTALL-FROM-WINDOWS.md).

Do this once in each environment:

1. **Transfer the bundle and verify it** on the admin host:

   ```bash
   tar -xf esm-bundle-<version>.tar && cd esm-bundle-<version>
   sha256sum -c SHA256SUMS            # every line must say OK
   ```

2. **Write the environment's values file:**

   ```bash
   cp values/portal.example.yaml prod.yaml
   ```

   Set the environment, which is shown on every page:

   | Environment | `portal.environment` | `portal.name` | `portal.color` (keep the quotes) |
   |---|---|---|---|
   | Production | `prod` | `Production` | `"#b42318"` (red) |
   | Test | `test` | `Test` | `"#b54708"` (orange) |
   | Development | `dev` | `Development` | `"#175cd3"` (blue) |

   Then set the registry, the ingress host and its TLS Secret (or `api.service.type: LoadBalancer`), and the
   database: your PostgreSQL's Secret ([above](#the-portals-database)). To use your organization's CA for every
   cluster at once, paste it in `caBundle.pem`. For the ingress certificate:

   ```bash
   kubectl create namespace esm
   kubectl -n esm create secret tls esm-tls --cert=esm.crt --key=esm.key
   ```

3. **Install:**

   ```bash
   ./install.sh --registry harbor.example.local/esm --namespace esm --values prod.yaml
   ```

   The script verifies the checksums, loads the image, pushes it to the registry and runs
   `helm upgrade --install --wait`. It ends by printing the next steps.

4. **Sign in** at the address you chose, as `admin`, with the generated password:

   ```bash
   kubectl -n esm get secret esm-app -o jsonpath='{.data.ESM_BOOTSTRAP_ADMIN_PASSWORD}' | base64 -d; echo
   ```

   Keep `admin` as the way in when AD is down. Give people their own accounts (**Admin → Users**) or AD sign-in.

5. **Back up the Secret `esm-app`.** It holds the key that decrypts the passwords the portal stores:

   ```bash
   kubectl -n esm get secret esm-app -o yaml > esm-app-prod.yaml    # keep it somewhere safe, offline
   ```

Do the same in the next environment with its own values file. Each portal has its own accounts, password and
key. The full guide, with doing it by hand and troubleshooting, is [INSTALL.md](deploy/airgap/INSTALL.md).

## Connect your Elasticsearch clusters

**1. Create the read-only account on each cluster**, in Kibana Dev Tools as `elastic` (or another admin):

```
PUT _security/role/esm_monitor
{
  "cluster": ["monitor", "monitor_snapshot", "read_ilm", "read_slm", "read_pipeline", "read_security"],
  "indices": [
    { "names": ["*"], "privileges": ["monitor", "view_index_metadata"], "allow_restricted_indices": false }
  ],
  "metadata": { "managed_by": "esm" }
}

PUT _security/user/esm-monitor
{
  "password": "<a strong password, different on each cluster>",
  "roles": ["esm_monitor"],
  "full_name": "ES Manager (read-only)"
}
```

This account reads the cluster's state, the indices' metadata and mappings, lifecycle policies, snapshots,
pipelines, users, roles and API keys. It cannot read documents or change anything. An API key created as this
user works too.

**2. Open the firewall** from the portal's pods (the Kubernetes nodes, or with NSX the namespace's egress
address) to the cluster's nodes on port 9200.

**3. Register the cluster** in **Admin → Clusters → Add cluster**:

- **Name**, **Short name**, **Environment**, and a **Kibana URL** (optional, for links).
- **Node URLs:** two or more, e.g. `https://es-node-01.example.local:9200`. If one is down, ES Manager uses the
  next.
- **Authentication:** user and password (`esm-monitor`), or an API key.
- **CA certificate (PEM):** the cluster's CA. You can leave it empty if `caBundle.pem` in the values holds it.
- **Certificate checking:** Strict. Choose Relaxed only for an older internal CA that Strict refuses (for example
  "Missing Authority Key Identifier"): the chain and the host name are still checked.
- **Test connection** shows the version, the license and which features the account allows. Then **Save**.
- **Older clusters:** Elasticsearch 7.5 and newer. A 7.x cluster with a basic license often has no security: choose
  authentication **None (security disabled)** and `http://` node URLs. ES Manager reads only what the cluster's
  version has (data streams from 7.9, field usage from 7.15), and Test connection says what it leaves out.

The first collection runs within a minute, and the cluster appears in the **Fleet**. Repeat for every cluster of
the environment.

**4. Check the result.** Each cluster's **Overview** shows when it was last collected and which privilege is
missing, if any. `kubectl -n esm exec deploy/esm-worker -- esm collect-once --cluster <short name>` runs one
collection and explains each step.

**5. Set up the telemetry store** (optional, recommended). On one cluster of the environment (8.7 or newer),
create the role in `es-setup/esm_telemetry_writer-role.json` (it allows only `esm-*`) and a user for it, for
example `esm-telemetry`. Then, in **Admin → Telemetry store**, enter its node URLs, the user and the CA, and
press **Test, prepare and save**. The portal creates its data streams and lifecycle policy there.

**The accounts the portal uses:**

| Account | Where | What it can do | Kept by the portal |
|---|---|---|---|
| `esm-monitor` (role `esm_monitor`) | Every cluster | Read metadata | Yes, encrypted |
| The same user, with role `esm_audit_reader` | The cluster that holds the audit log stream | Read that stream | |
| The same user, with role `esm_disk_usage` (optional) | Any cluster | Measure the disk each field takes | |
| `esm-telemetry` (role `esm_telemetry_writer`) | The telemetry cluster | Write and read `esm-*` only | Yes, encrypted |
| `esm-sample` (role `esm_sample_reader`, optional) | Clusters whose documents admins may look at | Read the documents you allow | Only if saved for a cluster, encrypted |
| A DBA's own admin account | A cluster, while applying a setup or an automation | What that setup needs (`manage_*`) | **Never**: typed for that apply |
| An AD service account, e.g. `svc-esm` | Active Directory | Search users and groups | Yes, encrypted |

All the roles, in Dev Tools and `curl` form, with what each privilege is for, are in
[es-setup/README.md](deploy/es-setup/README.md).

**Who did what** (optional) needs the clusters' security audit logs, a Platinum feature:

1. Turn on `xpack.security.audit.enabled: true` on every node (`elasticsearch.yml`, a rolling restart).
2. Ship the audit log with Filebeat on every node into `logs-elasticsearch.audit-default` on one cluster of the
   same network. The bundle has the configuration: `es-setup/filebeat-audit.yml`. Filebeat comes from your Elastic
   distribution.
3. Give `esm-monitor` the role `esm_audit_reader` on that cluster.
4. In **Admin → Audit logs**, **Test**, then **Connect**. The telemetry store must be set up first.

Section 7 of [es-setup/README.md](deploy/es-setup/README.md) has every setting, the Filebeat account's role, and a
30-day lifecycle policy for the stream.

## Finish the setup

The portal's own checklist is in **Help → Set up a new environment's portal**. In short:

- **Admin → Directory (AD):** sign-in with AD accounts over LDAPS: the domain controllers, the service account,
  where users are, and the CA. Map your DBA team's AD group to **admin** (and others to **viewer**). Press **Test**
  with a user, then turn sign-in on. Details: [INSTALL.md, section 6](deploy/airgap/INSTALL.md#6-sign-in-with-active-directory-optional).
- **Admin → Environments → Portals of the other environments:** the addresses of the other environments'
  portals, shown as links at the top of every page. You can put the same list in every portal: a portal leaves
  its own address out.
- **Projects:** one for each team, with its AD groups (their members become the project's developers) and rules
  for which index patterns it owns.
- **Admin → Notifications:** a chat webhook and/or email for new advisor findings, with the portal's address so
  messages link back to it.
- **Guides:** import your guides and runbooks (Word, Markdown or text files, or a .zip), or another portal's
  export.

## Using it

**Roles:**

| Role | Who | Sees | Does |
|---|---|---|---|
| **admin** | The DBA team | Everything, the runbooks too | Registers clusters, reviews and sets up requests, assigns owners, writes guides, runs automations, sets up the portal |
| **viewer** | People who need to look | Everything except the runbooks and automations | Looks; runs **Scan now** |
| **developer** | The teams | Their projects, index patterns and requests, and the guides | Asks for Elasticsearch, follows their requests |

**The pages:**

| Page | What you do there |
|---|---|
| **Fleet** | See every cluster of the environment. Open one for its nodes, indices, shards, settings, templates, lifecycle, snapshots and security, and its **Report** (indices by system and pattern, storage per month, disk left before the watermark, **Scan now**, **Download HTML**) |
| **Data catalog** | Index patterns and data streams, their mappings and fields, history, conflicts, field search, disk per field |
| **Projects** | Who owns what; patterns nobody owns, with suggested owners; a project's report |
| **Requests** | Teams ask for Elasticsearch; the DBA team reviews, approves and sets it up |
| **Activity** | The timeline of every change and who made it; who did what, from the audit logs |
| **Advisor** | Findings of the best-practice checks, each with a fix to run in Dev Tools; acknowledge or suppress |
| **Reports** | Disk capacity forecast, growth, usage by project, request turnaround; CSV |
| **Guides** | Guides for the teams and runbooks for the DBA team |
| **Runbooks** (admins) | The DBA team's runbooks and scripts from git: by topic and platform, steps to tick, your values in every command |
| **Automations** (admins) | Changes made from a few fields: a dry run, then apply or a script |
| **Help** | An article for every page, in Hebrew and English, with tours. The **?** button opens the page's article |

**A team asks for Elasticsearch:**

1. A developer opens **Requests → New request**: their project, each dataset with an example document (ES
   Manager suggests the fields and their types), how much data and for how long, who writes and who reads.
2. The DBA team reviews it: the clusters ranked by how well the data fits, the recommended setup (data stream or
   index with an alias, logsdb or time series, mapping, lifecycle, roles, API keys) and why. They change what
   they like, then approve, ask for changes, or reject. The conversation keeps every comment.
3. On **Setup**, **Dry run** shows each step against the cluster. Then **Apply…** with a DBA's admin account
   (used for that apply, never stored), or **Download script** and run it yourself. New API keys are shown once,
   to whoever applies: hand them to the team.
4. The portal checks the cluster with its read-only account and marks the request set up: at once after an apply,
   and on **Check the cluster** after a script (on its own every 5 minutes with automatic collection). The team's **Guide** tab tells them where to write, with which key, and how to search.
5. Later, anyone in the project can ask for a **change** or to **retire** the project, from its page. Retiring
   ends its access and keeps its data: only the DBA team deletes data, with a script the portal gives and never
   runs.

**Every day:** the **Fleet** for health, the **Advisor** for findings, **Activity** for who changed what, and
**Reports → Capacity** for disk. Each person chooses Hebrew or English, light or dark, in the menu at the top.

The [user guide](docs/USER-GUIDE.md) goes through every page.

## Running it

| Task | How |
|---|---|
| Upgrade | Transfer the new bundle, take a backup, and run the same `install.sh` with the same values file. The database is migrated by itself |
| Back up | With your PostgreSQL's operator: Tanzu Postgres, a `PostgresBackupSchedule` (daily), or a `PostgresBackup` now |
| Restore | With the operator (Tanzu Postgres: a `PostgresRestore`), the portal stopped meanwhile, and the same Secret `esm-app`: [INSTALL.md, section 10](deploy/airgap/INSTALL.md#10-backups-and-restore) |
| Is it healthy? | `GET /healthz` (the process is up), `GET /readyz` (the database answers, at this version) |
| Logs | `kubectl -n esm logs deploy/esm-api` and `deploy/esm-worker`: one JSON object per line |
| One collection, step by step | `kubectl -n esm exec deploy/esm-worker -- esm collect-once --cluster <short name>` |
| Lost the admin password | `kubectl -n esm exec -it deploy/esm-api -- esm create-admin --username admin` |
| How long history is kept | Change timeline 400 days, objects deleted from the clusters 30 days, sign-ins and admin actions 730 days (`config.retention.*`) |

Upgrades, backups, the master key, logs, sizes, the network policy and troubleshooting are in
[OPERATIONS.md](docs/OPERATIONS.md).

## Security in short

- ES Manager reads metadata only, with a read-only account. It never reads documents, except in the optional
  sample viewer (off by default; every view is recorded).
- It changes a cluster only when an admin applies an approved setup or an automation, with an account typed for
  that apply and never stored, or when the admin runs the script it gives.
- The passwords it stores (clusters, AD, telemetry) are encrypted with the key in the Secret `esm-app`. API keys
  it creates are shown once and never stored. People's passwords are hashed (Argon2).
- The database's password stays in a Kubernetes Secret (your operator's, or `esm-app`), and the connection to
  your PostgreSQL can be made to use TLS, with its certificate checked against its CA.
- Everything it needs is in the image: no internet, no outside scripts or fonts, and a strict
  Content-Security-Policy.
- Its pods run as a non-root user, with a read-only filesystem and no Linux capabilities (Pod Security
  "restricted").
- Every sign-in and admin action is recorded in the portal's database (kept 730 days).
- Each bundle has a software bill of materials (`sbom/`) and a vulnerability scan (`scan/`).
- The portals of different environments never connect to each other.

## Where things are

| Document | In the repository | In the bundle |
|---|---|---|
| This README | `README.md` | `README.md` |
| Installing, step by step, with troubleshooting | [`deploy/airgap/INSTALL.md`](deploy/airgap/INSTALL.md) | `docs/INSTALL.md` |
| Building on Windows from the zip; installing without ingress or certificates | [`docs/INSTALL-FROM-WINDOWS.md`](docs/INSTALL-FROM-WINDOWS.md) | `docs/INSTALL-FROM-WINDOWS.md` |
| Preparing the clusters: roles, audit logs, Filebeat | [`deploy/es-setup/README.md`](deploy/es-setup/README.md) | `es-setup/README.md` |
| Running it: upgrades, backups, master key, logs, network | [`docs/OPERATIONS.md`](docs/OPERATIONS.md) | `docs/OPERATIONS.md` |
| Using it, page by page | [`docs/USER-GUIDE.md`](docs/USER-GUIDE.md) | `docs/USER-GUIDE.md` |
| The help articles (also in the portal) | [`frontend/src/help/articles/`](frontend/src/help/articles/) | `docs/help/` |
| The Troubleshooting articles (also in the portal) | [`frontend/src/troubleshooting/articles/`](frontend/src/troubleshooting/articles/) | `docs/troubleshooting/` |
| What changed in each version | [`docs/CHANGELOG.md`](docs/CHANGELOG.md) | `docs/CHANGELOG.md` |
| The cluster report as a script, for hosts without the portal | [`tools/es_index_report.py`](tools/es_index_report.py) | `tools/es_index_report.py` |
| Building a release, local development and tests | [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) | `docs/DEVELOPMENT.md` |
| Building the image inside, without internet: what it needs | [`docs/BUILD-WITHOUT-INTERNET.md`](docs/BUILD-WITHOUT-INTERNET.md) | `docs/BUILD-WITHOUT-INTERNET.md` |
