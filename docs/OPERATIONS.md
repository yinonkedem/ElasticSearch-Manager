# Running ES Manager

For the DBA team that runs a portal: what runs, how to upgrade it, back it up, rotate its key, read its logs,
and what to do when something is wrong. Installing a portal is in INSTALL.md (in the bundle's `docs` folder;
`deploy/airgap/INSTALL.md` in the repository); using it is in [USER-GUIDE.md](USER-GUIDE.md).

## What runs

One portal per environment (Helm release `esm`, namespace `esm`). The portals never connect to each other; each
can show links to the others (**Admin → Environments → Portals of the other environments**), which only the
browser follows.

| Pod | Replicas | What it does | Health |
|---|---|---|---|
| `esm-api` | 2 | The portal and its REST API (port 8080) | `GET /healthz` (process up), `GET /readyz` (database reachable and at this version's schema) |
| `esm-worker` | 1 (a 2nd replica would wait as a hot standby) | Collects every cluster, reads audit logs, runs the advisor, verifies setups, daily cleanup | A heartbeat file every 30 s; Kubernetes restarts it when the file is 2 minutes old |

The database is your PostgreSQL, for example a Tanzu Postgres instance (INSTALL.md, "The database"): the chart
installs no database and no volume, and the operator keeps the instance available and backs it up.

Before each pod starts, an init container brings the database schema up to this version (one at a time, under a
database lock). Only one worker leads at a time (a PostgreSQL advisory lock); a standby takes over within
seconds.

The worker's schedule:

| Work | Every |
|---|---|
| Cluster health / nodes | 30 s / 60 s |
| Indices and sizes / mappings, settings, aliases, lifecycle | 5 min / 10 min |
| Templates, policies, pipelines, snapshots / users, roles, API keys | 15 min / 15 min |
| Audit log streams (who did what) | 1 min |
| Advisor checks, then notifications | 15 min |
| Setups waiting to be verified (requests) | 5 min |
| Cleanup of history past its retention | daily |

## Upgrades

1. Transfer the new bundle and verify it (`sha256sum -c SHA256SUMS`).
2. **Take a backup** of the database with its operator (below): schema migrations only go forward.
3. Run `./install.sh` with the same values file, or `helm upgrade` as in INSTALL.md.
4. Watch the rollout: `kubectl -n esm rollout status deploy/esm-api`. The init containers migrate first; the API
   reports ready only when the schema matches.

Rolling back: `helm rollback esm` returns to the previous image, but not to the previous schema. If the
previous version must run again, restore the backup taken in step 2 after the rollback.

Tested: `make upgrade-test` installs the previous release in kind (Pod Security "restricted"), adds data,
upgrades to this version with `helm upgrade`, and checks the data and the new pages (also in Hebrew).
`make k8s-test` installs this version. Both run on a stand-in for your PostgreSQL handed over the way Tanzu
Postgres does it: the app user Secret, an app user that does not own the database, TLS checked with verify-full.

## Backups and restore

The portal's data is in your PostgreSQL: back it up with its operator. With Tanzu Postgres, a
`PostgresBackupSchedule` (to the S3-compatible store of a `PostgresBackupLocation`, for example MinIO in your
network), a `PostgresBackup` for one now, and a `PostgresRestore` to bring one back (also to a point in time).
Stop the portal while restoring in place (`kubectl -n esm scale deploy/esm-api deploy/esm-worker --replicas=0`,
then back to 2 and 1). The restored portal needs the same master key (below): keep the Secret `esm-app` with the
backups.

What is not in the database: the history behind the charts, the audit-log counts and the audit events kept
one by one live in the telemetry store (`esm-*` data streams on the cluster you chose); back that up with your
usual Elasticsearch snapshots if you need it.

## The master key

Cluster passwords and API keys, the AD bind password, saved sample-viewer accounts, the telemetry account and
notification secrets are encrypted with the master key (`ESM_MASTER_KEYS` in the `esm-app` Secret, generated
at install and kept on uninstall). **Keep a copy of it with your backups**: without it, a restored database
cannot use its stored credentials (you would re-enter them).

To rotate it:

1. Put the new key first and keep the old one: `ESM_MASTER_KEYS=<new>,<old>` (Helm value `secrets.masterKeys`,
   or your own Secret), and roll out.
2. Re-encrypt everything with the new key: `kubectl -n esm exec deploy/esm-api -- esm rotate-key`.
3. Remove the old key from the list and roll out again.

A new key: `python3 -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'`.

## Accounts

- The first admin's password is in the `esm-app` Secret (`ESM_BOOTSTRAP_ADMIN_PASSWORD`). Local accounts always
  win their name over AD: keep at least one as a break-glass account.
- Reset a password, or create another local admin:
  `kubectl -n esm exec -it deploy/esm-api -- esm create-admin --username <name>` (it asks for the password).
- Everything done in the portal (sign-ins, changes, applies, automation runs, guide changes, sample views) is
  in the portal audit log (`portal_audit` table), kept 730 days. Automation runs (values, requests, results, the
  Elasticsearch account's name) are kept as long; values of secret fields (passwords) are never kept: they
  show as `********`.
- Elasticsearch accounts typed to apply a request or run an automation are used for that call and never stored
  on the server. The admin may keep one in their browser tab's memory for 30 minutes; it is never written to the
  browser's storage, and reloading or signing out forgets it.

## Guides and runbooks

- Guides, their versions, their pictures and the Word documents they were made from are in the database: its
  backups have them.
- **The runbooks that come with ES Manager**: each version carries a copy of the DBA team's runbooks repository
  (the commit is in `backend/esm/builtin_runbooks/SOURCE.json`). `esm migrate` puts it into a portal that has no
  runbooks yet, once (several pods starting together are fine: one of them does it). It never changes a portal
  that has runbooks: there, **Runbooks** offers what is new. To start a portal without them: `ESM_SEED_RUNBOOKS=false`
  (Helm `config.seedRunbooks: false`).
- To give another environment's portal the same guides, **Export all (.zip)** here and **Import** the file
  there (with **Update guides that have the same short name** to update rather than add copies). The file
  keeps titles, categories, tags, who reads each guide (everyone or the DBA team) and the pictures.
- The export keeps the Word documents too, so the other portal offers them as well.
- Limits: a picture up to 2 MB (PNG, JPEG, GIF or WebP; a larger picture in a Word document is left out, and
  the import says which); a text up to 1 MB; a Word document up to 20 MB; an import up to 50 MB and 500 files.
  Pictures uploaded while writing a new guide that is never saved are removed after 7 days.

## Retired projects

A retire request ends a project's access: ES Manager invalidates the API keys it made for the project and
removes the roles and role mappings it made, on the cluster of the request (one request per cluster where the
project has access). It never deletes data. To delete a retired project's data, an admin downloads
**Delete script…** from the project's **Report** (audited as `project.delete_script`), reads it, takes a
snapshot if needed, and runs it in Kibana Dev Tools. The project, its requests and its report stay in the
portal; deleting the project in **Projects** removes only the portal's record.

## The cluster report

- Each cluster's **Report** tab is built from what the portal already collected: it makes no call to the cluster.
  Its numbers come from the same code as the standalone tool below (`backend/esm/reports/es_index_report.py`).
- **Scan now** asks the worker to run the cluster's collection jobs at once (all but field usage). The worker picks
  it up within 2 seconds; one scan per cluster runs at a time, a scan that does not end in 10 minutes is marked
  failed, and so is one the worker could not finish (a restart, or the cluster's connection changed). Scans are
  audited as `cluster.scan`; viewers and admins may scan.

## Collection on demand

`config.collection` (`ESM_COLLECTION`) decides when the worker reads the clusters:

- **`on_demand`** (the default): only when someone presses a **Scan** button on a cluster's page, one per part
  (Health, Nodes, Indices, Templates and settings, Security, Components, Field usage, Audit logs) or **Scan
  everything** (all but field usage and the audit logs). The parts of a scan run one after another, never two at
  once. By itself the worker reads only each cluster's health, every 5 minutes, and its version, nodes and
  privileges once when it starts. The audit logs are read by the **Audit logs** button, up to 50 seconds per
  press: a long backlog takes several presses.
- **`automatic`**: every part on its own schedule, as before 2.4 (health every 30 seconds ... field usage every
  hour, audit logs every minute). Use it where the clusters can take it and you want history and alerts without
  anyone pressing.

The Advisor's **Indices nobody uses** and **Indices to force merge** count time between **Indices** scans: scan
the indices of each cluster now and then (a weekly scan is enough), or their quiet time cannot add up.

What on demand gives up: change events (an index created, a node leaving, a template changed) are found at the
next scan, not within minutes; the charts have points only where a scan or the health check measured; the
advisor checks, and sends its notifications, only when an admin presses **Check now** on the Advisor page, on
what the last scans found. A red cluster or an unreachable one is still noticed within 5 minutes. A setup run as a
script is checked when an admin presses **Check the cluster** on its request. With `automatic`, the advisor also
runs every 15 minutes and waiting setups are checked every 5 minutes.
- The low watermark comes from the cluster's settings (`cluster.routing.allocation.disk.watermark.low`, its
  `max_headroom` on 8.5 and later, and `threshold_enabled`), per data node; the Capacity report uses it too.
- **Naming rule…** (admins, audited as `report.naming`) is one setting for the portal: the separators between the
  words of a name, forced patterns, and whether internal indices count. System rules of projects follow it.
- **Download HTML** is rendered by the server in the reader's language; the file loads nothing from outside.

## The cluster report without the portal

`tools/es_index_report.py` (in the bundle, and in the repository) is the same report as a single file: Python 3.6 or
later, standard library only, nothing to install. It reads a cluster with read-only calls (`/`, `_cat/indices`,
`_data_stream`, `_cluster/health`, `_cat/allocation`, the disk settings of `_cluster/settings`; the `monitor`
privilege is enough) and writes one self-contained HTML page (plus CSV or JSON on request):

```bash
# a live cluster; the password from the environment (or a prompt)
ES_PASSWORD=... ./es_index_report.py --url https://es01:9200 --user elastic --cacert ca.crt --csv
# offline: a saved _cat/indices on one host, the report on another
./es_index_report.py --from-file indices.json
# measured growth: run it monthly with the same history file
./es_index_report.py --url https://es01:9200 --user elastic --cacert ca.crt --history /var/lib/es-report/history.json
# a small web page that refreshes every 30 minutes (localhost; --web-user asks for a login)
ES_PASSWORD=... ./es_index_report.py --url https://es01:9200 --user elastic --cacert ca.crt --serve --interval 30
```

`--help` lists every option (`--pattern`, `--separators`, `--include-system`, `--index-filter`, `--api-key`).

## Logs

Every pod logs one JSON object per line to stdout (`ESM_LOG_JSON`). Useful events:

| Event | Meaning |
|---|---|
| `collect.job_failed` | A collection job failed for one cluster (`error` says why); the cluster page shows it too |
| `audit.source_failed`, `audit.correlated` | Reading an audit stream failed; changes matched to their authors |
| `advisor.run`, `advisor.rule_errors` | An advisor pass (findings, opened, resolved); a rule that failed (others still run) |
| `advisor.notify_failed` | The webhook or the mail server refused a message (messages go out in the language set in Admin → Notifications) |
| `telemetry.write_failed` | The telemetry store refused points (see Troubleshooting) |
| `housekeeping.done` | The daily cleanup and how many rows it removed |
| `collect.scan_started`, `collect.scan_done`, `collect.scans_failed` | Scan now: a scan began, ended (`failed` lists the jobs that failed), or the worker could not read the scans |
| `worker.leader_acquired`, `worker.standby` | Which worker replica leads |

## Size and limits

Measured with `make scale-check` (2 clusters of 10,000 indices each, 20,000 indices in 1,210 index patterns,
on a laptop): the first full collection took 10.5 s, each later one 6.3 s, the advisor 1.7 s, and every API
page answered in under 0.1 s, except the list of unowned index patterns (about 0.9 s). The cluster's index list
and the catalog send about 1 MB to the browser at that size.

The database grows mostly with the change timeline and mapping history (kept 400 days by default) and the
advisor's resolved findings (kept as long); `config.retention.*` sets these.

Database connections: each API pod opens up to 15 (5 kept, 10 more in bursts) and the worker up to 16, so about
50 at most with two API pods (more with more replicas); usually 10 to 15. Leave that much room under your
PostgreSQL's `max_connections`.

## Network

- Inbound: only port 8080 of the API pods (`networkPolicy.apiIngressFrom` to narrow it to the ingress
  controller).
- Outbound: not limited by default. `networkPolicy.egressTo` limits the API and worker pods to DNS, the database
  (on `postgresql.port`) and the destinations you list: the clusters (9200), AD (636), the mail server, the chat
  webhook.
- Your PostgreSQL: if its namespace limits what may connect to its pods, allow the portal's namespace on its port
  (5432).

## Security of the portal itself

- The image runs as uid 10001 with a read-only root filesystem, no Linux capabilities, no privilege escalation
  and the runtime's default seccomp profile (Pod Security "restricted"); it holds no set-user-id programs and
  no package manager.
- Each bundle has the image's software list (`sbom/`, SPDX) and a vulnerability scan (`scan/`, Trivy, HIGH and
  CRITICAL). For 2.0: no vulnerability in ES Manager's Python packages; 50 HIGH, 0 CRITICAL in Debian 13
  base packages (util-linux, perl, ncurses, systemd libraries...), none with a fix released yet. They are in
  programs and features the portal never uses (for OpenSSL, QUIC), and the restrictions above stop the privilege
  escalations they describe. Each
  build applies every Debian security fix available that day.
- Passwords are hashed (Argon2); credentials ES Manager stores are encrypted with the master key; API keys the
  portal creates are shown once and never stored; no document content is stored.
- Pages are served with a strict Content-Security-Policy (no outside scripts, styles, fonts or frames), and with
  HSTS when the portal runs behind HTTPS (`config.secureCookies`, on by default).

## Troubleshooting

| Symptom | Likely cause | What to do |
|---|---|---|
| A cluster shows "cannot be collected" | Network, a changed password, an expired API key, TLS | Admin → Clusters → the cluster → Test connection says which |
| "Missing Authority Key Identifier" in a connection test | An older internal CA | Choose certificate checking **Relaxed** for that cluster (the chain and host name are still checked) |
| AD users cannot sign in | Bind account, LDAPS certificate, group mappings | Admin → Directory (AD) → Test with a user name shows each step |
| No "who" on changes | No audit stream connected, or `esm-monitor` cannot read it | Admin → Audit logs → Test |
| Audit log "catching up" for a long time | Very busy audit stream | Leave out chatty service accounts with `ignore_filters` (es-setup README, section 7) |
| `telemetry.write_failed` "outside of ranges of currently writable indices" for a few minutes | The host's clock jumped (a VM resumed): time series data streams accept points only near now | Nothing: Elasticsearch moves the window within minutes; the gap stays in the charts |
| The advisor shows "Some checks failed" | A rule raised an error on unusual data | The message names the rule; other rules still run; send the error to whoever maintains ES Manager |
| Notifications do not arrive | Webhook or SMTP settings, or `egressTo` | Admin → Notifications → Send a test shows the error |
| The portal answers 503 on `/readyz` after an upgrade | Migrations still running, or the database is unreachable | `kubectl -n esm logs deploy/esm-api -c migrate` |
| The portal cannot use your PostgreSQL | Address, password, TLS or privileges | The error in `kubectl -n esm logs deploy/esm-api -c migrate`; INSTALL.md, Troubleshooting, explains each |
