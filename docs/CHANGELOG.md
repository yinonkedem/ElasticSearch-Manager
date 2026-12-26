# Changes

## 2.7.0

**Every runbook in Hebrew and English, and the portal's Hebrew reviewed.**

- **Runbooks in two languages.** A Hebrew version sits next to a runbook in git as `<name>.he.md`
  (`01-deploy.he.md` next to `01-deploy.md`, with only `topic:` in its header). The portal shows the two as one
  runbook with an **English / עברית** switch, opens it in the language chosen last (else the portal's), and lists
  titles and topics in it. Your values fill in the commands in either language; links from either language work;
  the import preview tags runbooks that come with Hebrew. A change in the Hebrew alone is a new version.
- **All 11 runbooks that come with ES Manager are in Hebrew too**: the commands, code blocks and file names exactly
  as in English (checked block by block), the text translated, and in-page links pointing at the Hebrew headings.
- **The portal's Hebrew, reviewed string by string** (about 3,000 texts and every help article): over 130 fixes.
  Wrong meanings corrected (for example "a license about to expire", "will expire in", "no permission" instead of
  "forbidden"), the same words for the same things everywhere (lifecycle, health, Apply, credentials), and one
  way of addressing the reader.
- Runbooks may say `kind: troubleshooting`, which also lists them on the Troubleshooting page.

## 2.6.0

**Troubleshooting: common Elasticsearch problems, where the scans found them, and how to fix them.**

- A **Troubleshooting** page (admins), in English and Hebrew: a node whose service stopped (with the steps on the
  RHEL server), a red or yellow cluster, a full disk with indices blocked for writes, heap pressure and circuit
  breakers, a busy CPU and slow searches, rejected requests, lifecycle errors, too many fields, too many shards,
  failing snapshots, and a cluster ES Manager cannot reach. Each says how to see it, its causes, and the fixes in
  Kibana Dev Tools or on the servers.
- Each problem says where the last scans found it, from what they stored (no request to the clusters), with that
  cluster's commands, and for a node that left, its server and the commands to run there.
- **Apply** opens the fix as a built-in automation, filled in, with a dry run first and an admin account for that
  run. Seven new built-in automations: remove the disk write block, retry failed shards, switch allocation back
  on, retry a lifecycle step, clear the fielddata cache, cancel a task, take a snapshot now.
- The 5-minute health check notices when fewer nodes answer than the last Nodes scan saw (with no request of its
  own): the cluster's page says so, and Activity records it once, and again when they are back.
- Three new advisor checks: **Node not in the cluster**, **Shard allocation switched off**, **Busy CPU**.
- Guides tagged `troubleshooting`, and runbooks with `kind: troubleshooting`, show on the page too.
- The runbooks that come with ES Manager have a new one: **replace the Elasticsearch node certificates on RHEL
  VMs (same CA)**, under Certificates, On VMs: one rolling restart, checks before it, clean-up and rollback.
- New guide: [building on Windows and installing without ingress or certificates](INSTALL-FROM-WINDOWS.md).

## 2.5.1

**On demand, nothing runs by itself but the 5-minute health check.**

- The **Advisor** checks only when an admin presses **Check now** on the Advisor page, no longer every 15
  minutes. **Check now** also sends the notifications of what is new (webhook and email), which the 15-minute run
  used to do. The check reads only what the scans stored, never the clusters: scan a cluster first to check it as
  it is now. The Advisor page says how it runs.
- A setup run as a script is checked on the cluster when an admin presses **Check the cluster** on its request,
  no longer every 5 minutes. After an **Apply** it is checked at once, as before.
- With `config.collection: automatic` both run on their schedules as before (and the buttons still work).

## 2.5.0

**Indices nobody uses, indices to force merge, and clusters as old as Elasticsearch 7.5.**

- **Indices nobody uses** (Advisor rule `indices.unused`, under Lifecycle and retention): an index pattern (a data
  stream, rollover alias, daily indices, or one index) with no search and no write for 30 days (you can change
  this), with its size, and Dev Tools requests to check, snapshot, delete or close it. A pattern counts as used if
  any of its indices is searched. It is a warning from 100 GB, otherwise info.
- **Indices to force merge** (`indices.forcemerge`, under Shards): indices with no writes for 2 days that still
  have 2 or more segments per primary shard and at least 0.1 GB. Never the index being written to, an index
  whose ILM policy already force merges, a data stream lifecycle index, a searchable snapshot or a frozen index.
  The fix blocks writes, then merges to one segment.
- How it knows: every **Indices** scan reads each index's search and write counters (and now its segment count,
  in the same request). If a counter did not grow between two scans, there was nothing in between. A counter
  starts again when a node restarts or a shard moves, so the quiet time is counted only from scans that saw it.
  Scan the indices now and then (once a week is enough) so that the time adds up. Indices the portal already
  knew count from their last scan before the upgrade.
- The **Indices** tab shows each index's **Search** rate and **Last used** ("not used for 40 d", with the
  dates in its tooltip), and its segments in the tooltip of **Shards**.
- **Elasticsearch 7.5 to 7.14, and clusters without security.** Tested on 7.5.2 with a basic license, no
  security and plain HTTP (choose authentication **None (security disabled)** and `http://` node URLs). ES
  Manager reads from each cluster only what its version has: no data streams or index templates before 7.9 (the
  legacy `_template`s are read), no field usage before 7.15 (the **Field usage** button is disabled and says
  why), no list of programs that connect before 7.13. On a cluster without security the Security scan reads
  nothing and the cluster's privileges say "security is off on this cluster". **Test connection** says which
  parts the version leaves out. Audit logs need a license with audit logging, as before.
- Developers: `make dev-legacy` starts `es-legacy`, Elasticsearch 7.5.2 without security, on http://localhost:9205.

## 2.4.0

**Clusters are read on demand, one part at a time, and a cluster's page shows its servers and what works with
it.**

- **Collection on demand (the new default).** ES Manager reads a cluster when someone presses a **Scan** button
  on its page, so the clusters carry almost no load from the portal. One button per part: **Health**, **Nodes**,
  **Indices**, **Templates and settings**, **Security**, **Components**, **Field usage**, **Audit logs**, and
  **Scan everything** (all but field usage and the audit logs). The parts of a scan run one after another; each
  button says when it last ran and who pressed it. By itself the worker reads only each cluster's health, every 5
  minutes, and its version, nodes and privileges when it starts. `config.collection: automatic`
  (`ESM_COLLECTION`) brings back the schedules of 2.3 (health every 30 seconds ... audit logs every minute).
- **Servers and components**, a new tab on a cluster's page, filled by the **Components** scan, from the
  Elasticsearch API only (ES Manager never logs in to the servers):
  - every server: the cluster's nodes with their OS, and the other servers that connect or send data;
  - what runs or connects there: Logstash (with its version), Beats, Kibana, Elastic Agent, from the nodes' HTTP
    clients; Beats 8 and 9 introduce themselves only as "beats";
  - which servers sent data in the last hour with which Beat and version, and their OS, also through Logstash:
    needs the optional role `esm_components_reader` (deploy/es-setup, section 8), which reads only six fields with
    field-level security, never a log line. Without it, the tab says so;
  - LLMs and models: inference endpoints (an OpenAI-compatible embedding service with its address, for example)
    and the models loaded in machine learning nodes; Elasticsearch's own preconfigured endpoints apart;
  - what index names show: Beats and their versions, stack monitoring per product, Logstash indices, Kibana, Fleet.
- **Nodes** shows each node's operating system (for example Red Hat Enterprise Linux 9.4), Java and CPUs.
- The **Scan now** of the Report tab is **Scan everything**; a finished scan is announced once.

Settings: `ESM_COLLECTION` (Helm `config.collection`): `on_demand` (default) or `automatic`.

## 2.3.1

**Building the image inside a network without internet.**

- [BUILD-WITHOUT-INTERNET.md](BUILD-WITHOUT-INTERNET.md): what building the image downloads (3 base images,
  about 290 npm packages, about 40 Python packages, Debian security updates), what to have inside instead (a
  registry and npm, PyPI and Debian mirrors, for example Nexus or Artifactory), how to check them, and how to build.
- The Dockerfile takes your registry and mirrors: `PYTHON_IMAGE`, `NODE_IMAGE`, `UV_IMAGE`, `NPM_REGISTRY`,
  `PIP_INDEX_URL`, `APT_MIRROR`, and `APT_UPGRADE=0` to skip the Debian updates. The packages are still the
  locked versions with their checksums. Left out, the build is as before.
- The Dockerfile no longer starts with a `# syntax=` line, which made Docker download a parser image from Docker
  Hub.
- `make build-needs` writes the exact base images and npm and Python packages of a version into
  `dist/build-needs-<version>/`, to fill or check a mirror.

## 2.3.0

**The runbooks come with ES Manager.**

- ES Manager now carries a copy of the DBA team's runbooks repository: the runbooks, and the scripts, templates
  and settings files in their folders, exactly what **Import from git** would take from a .zip. This version
  carries 10 runbooks and 38 scripts and files, among them the new RHEL VMs upgrade from 9.3.3 to 9.5.7 (with
  scripts, and by hand) and the RHEL VMs E5 semantic search.
- **A new portal starts with them**: `esm migrate` (the install's first step) puts them in a portal that has no
  runbooks yet. A portal that already has runbooks is never changed by itself.
- **An upgraded portal is offered what is new**: **Runbooks** shows "ES Manager comes with N new or updated
  runbooks and scripts" when the copy has runbooks or files the portal lacks, or newer versions of them; **Review
  and import** shows what would change, as for a .zip, before anything is kept. A runbook the portal got from a
  .zip after the copy was made is not counted as older.
- **Runbooks → Import from git** offers both: **Runbooks that come with ES Manager** or **A .zip from git**.
- A topic with two runbooks on the same platform (the RHEL upgrade with scripts, and by hand) names each by its
  file in the switch under the title, instead of two buttons that both say **On VMs**.
- For the team that builds ES Manager: `make runbooks RUNBOOKS=../elasticsearch` scans the runbooks repository,
  copies what the portal would import into `backend/esm/builtin_runbooks/` with the commit it comes from, and lists
  what is new, changed and removed; `make runbooks-check` fails when the copy is out of date.

Setting: `ESM_SEED_RUNBOOKS` (Helm `config.seedRunbooks`, default true): false starts a new portal without them.

## 2.2.0

**Export a runbook as a PDF or a Markdown file.**

- **Export** on a runbook (in place of Print): a **PDF**, through the browser's own Save as PDF, so the server
  needs nothing new; or one **Markdown (.md)** file.
- Choose the commands **with your values** or **as in git**, and whether to add the scripts and files the runbook
  uses, in full, at the end. Passwords are never in it: the portal does not keep them.
- The PDF opens with where the runbook comes from (topic, platform, version, path in git), which values its
  commands show, and who exported it when. It is named after the runbook.
- On paper, long lines in code blocks wrap instead of being cut off at the edge (guides and help too).

## 2.1.2

**Scripts under the runbook they belong to.**

- **Scripts and files** now shows a header per runbook, and under it the scripts, templates and settings files it
  uses, in the order the runbook names them. A runbook uses a file when it links to it or names it
  (`preflight.sh`, `scripts/check.sh`), in its own folder. A file several runbooks use shows under each; files no
  runbook names are listed at the end. **All files** still gives the plain list, and the platform choice works
  here too.
- Each script shows what it does in one line, taken from its own opening comment.
- A runbook's page and a script's **Used by** find their files the same way.

## 2.1.1

**Runbooks written with an env.sh, like the RHEL VMs runbook.**

- Variables in an `env.example.sh` no longer need `export`: `CLUSTER_NAME=es-prod` is a variable too, and a bash
  list such as `ES_IPS=(10.0.0.11 10.0.0.12 10.0.0.13)` is filled in as values separated by spaces. The file is
  shown and downloaded as `env.sh` with your values.
- A new runbook whose file name another runbook already has (`01-deploy.md`) gets its folder in its short name
  (`elk-airgap-01-deploy`), not a number; the earlier one keeps its name, so links to it still work.

## 2.1.0

**Runbooks and scripts from your git repository.**

- **Runbooks** (admins): the DBA team's runbooks, scripts and templates, imported from a .zip of your git
  repository (GitHub's **Download ZIP**, or `git archive`). A runbook is a Markdown file that starts with a short
  header (`topic`, `platform`, `kind`, `order`); the scripts, templates and settings files in its folder come with
  it.
- The import first shows what is new, changed, removed or unchanged, and nothing is kept until you apply it. Every
  change is a version; a runbook that left the repository is kept as removed, never deleted.
- Runbooks are grouped by topic, with an option per platform (**On VMs**, **On Kubernetes**), and open with their
  steps on the side to tick as you go.
- **Your values**: the runbooks' variables (`export HARBOR=...`) filled in once per portal, so per environment, and
  shown highlighted in every command, ready to copy. Passwords are never kept. **Download env.sh** gives all of
  them in one file.
- Scripts show what they say about themselves and the command that runs them, with fields for their arguments;
  the portal never runs them. Templates are shown and downloaded with your values filled in.
- Links between runbooks and to their scripts open in the portal.

No settings to change: the upgrade adds the new tables.

## 2.0.0

**Your PostgreSQL only: the portal connects to the database you give it, and installs none.**

- The chart no longer installs PostgreSQL: no database pod, no volumes, no backup sidecar. Give it your
  PostgreSQL, for example the Secret Tanzu Postgres makes for an instance's app user
  (`postgresql.existingSecret: <instance>-app-user-db-secret`). Without one, Helm stops before installing anything
  and says what to set.
- The database settings are one section, `postgresql` (in 1.8 `externalDatabase`): `existingSecret`,
  `secretKeys`, `host`, `port`, `database`, `username`, `password`, `sslMode`, `caSecret`, `caKey`. The single
  address (`externalDatabase.url`) is gone: give the Secret, or the parts.
- The bundle holds one image, ES Manager's (283 MB to transfer instead of 740 MB). `install.sh` loads and
  pushes only it, and asks for the values file (`--values`), which says which PostgreSQL to use.
- Backups are your PostgreSQL's (Tanzu Postgres: `PostgresBackupSchedule`, `PostgresBackup`, `PostgresRestore`):
  INSTALL.md, the README and OPERATIONS.md describe only those.
- Tests: `make k8s-test` installs the chart on a stand-in for Tanzu Postgres (the app user Secret, an app user that
  does not own the database, TLS checked with verify-full) and replaces `make k8s-test-own-db`; `make upgrade-test`
  upgrades 1.8.0 on the same stand-in.

Upgrading from 1.8 on your own PostgreSQL: in the values file, replace `postgresql.bundled: false` and
`externalDatabase:` with `postgresql:` (the same keys inside), then upgrade as before (OPERATIONS.md, Upgrades).
No migration. A portal on the bundled database first moves its data to your PostgreSQL: `pg_dump` from the bundled
one, `pg_restore` into yours, then the upgrade with the same Secret `esm-app`. Helm removes the bundled database's
pod; its volumes stay until you delete them.

## 1.8.0

**Your own PostgreSQL, for example Tanzu Postgres.**

- The portal can use a PostgreSQL you already run instead of the bundled one (`postgresql.bundled: false`). Give
  it the Secret your operator makes for the database (`externalDatabase.existingSecret`): with Tanzu Postgres,
  the instance's app user Secret (`<instance>-app-user-db-secret`), read as it is, so no password is copied
  into a values file and a new password reaches the portal when it restarts. The key of each part (host, port,
  database, username, password) can be changed for other operators, or the parts given in the values.
- TLS to PostgreSQL: `externalDatabase.sslMode` (`require`, `verify-ca`, `verify-full`...) with the CA from a
  Secret (`externalDatabase.caSecret`, for example the instance's TLS Secret) or from `caBundle`.
- One address still works (`externalDatabase.url`), now in any PostgreSQL form (`postgresql://...`, with
  `sslmode` and `sslrootcert` as libpq writes them); special characters in passwords need no escaping when the
  parts are given.
- With your own PostgreSQL the chart installs no database, volumes or backup sidecar; the network policy lets
  the portal reach the database's port. Wrong settings stop the install with a message that says what is missing.
- Documents: INSTALL.md shows Tanzu Postgres step by step (an instance for the portal, an instance you already
  have, TLS, backups with `PostgresBackupSchedule`, restores with `PostgresRestore`) and the errors you may meet;
  the README, OPERATIONS.md (backups, network, connections) and the example values describe both databases.
- Tested in kind (Pod Security "restricted"): the portal on a PostgreSQL handed over the Tanzu way, with an app
  user that does not own the database and TLS checked (`make k8s-test-own-db`).

Upgrading from 1.7: as before (OPERATIONS.md, Upgrades). No migration. Moving an installed portal from the
bundled database to your own means moving its data: `pg_dump` from the bundled one, `pg_restore` into yours, then
upgrade with the new settings and the same Secret `esm-app`.

## 1.7.1

**A README for using ES Manager.**

- `README.md`, in the repository and now at the top of the bundle, is the guide to the whole tool: how it is
  built (one portal per environment; the API, the worker and PostgreSQL in each), what it connects to and what
  not, whether you need a database (no: the chart installs PostgreSQL; your own is optional), what to prepare,
  installing it in each environment, connecting the clusters (the read-only account, the network, the CA, Test
  connection, the telemetry store, the audit logs), the accounts the portal uses, finishing the setup, using it,
  running it, and security in short.
- Building, local development and tests moved to `docs/DEVELOPMENT.md`.
- INSTALL.md lists the README, the documents and the standalone report script among the bundle's contents.
- The suggested banner color of Development is blue (`#175cd3`) everywhere, as INSTALL.md says.

The portal itself is unchanged. Upgrading from 1.7.0 is optional.

## 1.7.0

**Links to the other environments' portals.**

- Each portal shows links to the other environments' portals at the top of every page, next to its own name, for
  everyone who signs in. A click opens that portal in a new tab, on the same kind of page (the catalog opens the
  other portal's catalog; a page of this portal's own clusters, projects or requests opens that section).
- The DBA team lists them in **Admin → Environments → Portals of the other environments**: a name, the address
  and the banner color, in their order. The same list can go in every portal: a portal leaves its own address out.
  Only web addresses (`https://` or `http://`) are kept, with nothing to sign in with in them. Changes are audited.
- The portals never connect to each other: the links are for the browser only, and the earlier plan to join the
  portals into one main view is dropped.
- Messages about a field that is not valid read as written ("A color is written #rrggbb…"), without "Value error, "
  in front.

Upgrading from 1.6.0: as before (OPERATIONS.md, Upgrades). No migration.

## 1.6.0

**The visual guide editor.**

- Guides and runbooks are written in a **Visual** editor: the page as readers will see it, with a toolbar like a
  word processor's (text style, bold, italic, strikethrough, code, links with Ctrl+K or ⌘K, bulleted lists,
  numbered steps, checklists, notes, tips and warnings, code blocks with their language, tables with rows and
  columns to add or delete, pictures and lines). Markdown signs work as you type (`## `, `- `, `1. `, `**bold**`).
  Hebrew paragraphs read right to left as on the page.
- **Markdown** is still there, with the page beside it: one switch, and each browser remembers the last choice.
- Guides stay Markdown inside, so versions, search, export and import are unchanged. Opening a guide in the
  visual editor and saving it without a change keeps its text exactly. The rare guide the editor would write
  differently (a web address with `>` in it, in italics) opens in Markdown and says where.
- Pasting text copied from Word pastes the text (Word also puts a picture of it on the clipboard, which was
  uploaded instead); pasting a screenshot still adds the picture. Pictures can also be dropped on the text.
- Guides show two kinds of text as written: italic or bold text with an escaped sign or code in it
  (`*the \_source field*`), and a web address used as a link's text (`[https://old.example](https://new.example)`
  now goes to the link's own address, as in Markdown).
- The editor is TipTap (MIT license), built into the UI: nothing loads from outside.

Upgrading from 1.5.0: as before (OPERATIONS.md, Upgrades). No migration.

## 1.5.0

**The cluster report.**

- A **Report** tab on every cluster's page, from the DBA team's own report script: every index by **system** (the
  first word of its name) and **pattern** (the first two words), with each pattern's type (daily, weekly, monthly,
  yearly, rollover, data stream), health, indices, shards, documents, sizes, share, oldest and newest index, and its
  **project**. Click a pattern for its indices; group by system; filter; CSV.
- A **data stream** is one pattern under its own name; in Elastic's names (`logs-`, `metrics-`, `traces-`) the
  system is the dataset's first word, so `logs-orders.events-prod` and `orders-customers-v1` are one system.
- **Cluster health and disk**: the disk of each data node, what is free before the **low watermark taken from the
  cluster's settings** (a percent, a ratio or bytes; from 8.5, the 200 GB headroom of large disks), and the time
  left at the growth ES Manager measured in the last 30 days. The Capacity report uses the same watermark now
  (it assumed 85% before).
- **Storage per month and year of data**, by system, and the **size ES Manager measured** each day.
- **Scan now**: the worker collects the cluster at once (every job but field usage), and the report refreshes when
  it ends. Viewers and admins may scan; scans are audited.
- **Download HTML**: the whole report as one page, in the reader's language (Hebrew right to left too), that opens
  anywhere, also offline.
- **Systems and projects**: a project rule can now be a **system** (`orders`: every index whose first word is
  orders, on every cluster). **Link…** in the report gives a system without a project to a project, or to a new
  one of the same name. Admins set the naming rule (the separators, patterns of your own, internal indices).
- **The report without the portal**: `tools/es_index_report.py` in the bundle, Python 3.6+ and the standard library
  only. Fixed against the original script: data streams were missing (their `.ds-` indices were skipped), the
  watermark was always 85%, a year without data between older and newer indices stopped the report, times mixed
  local and UTC, and the `--serve` page's refresh button could be pressed by another site.
- Help: a new article (**The cluster report**); the articles on clusters, projects and reports cover it.

Upgrading from 1.4.0: as before (OPERATIONS.md, Upgrades). The migration (0014) adds the kind of an ownership rule
and the table of scans; it rewrites nothing.

## 1.4.0

**Change and retire requests, the project report, guides from Word.**

- **Ask for a change** on a project's page, for anyone in the project (or the DBA team). The request starts
  from what is set up now: change fields, retention, volumes, readers, add a dataset, or ask for **New API
  keys**. The project's short name and the names of datasets already set up stay, and a change cannot remove a
  dataset. The last step and the request page show **What changes**, compared with what is set up.
- The DBA team reviews a change like a new request, with its earlier choices kept. The plan updates only what
  differs (the dry run shows the rest unchanged), adds new fields to the data being written now, and makes API
  keys only when the team asks for new ones.
- **Retire the project…**: the team says why, and what they want for its data. Setting it up invalidates the
  API keys ES Manager made for the project and removes the role mappings and roles it made. **Nothing is
  deleted from the data**: indices, data streams, templates, policies and pipelines stay; only the DBA team
  deletes data. A project with access on more than one cluster needs a retire request for each, and shows
  **retired** when no cluster has its access.
- **Report** on every project: everything it has on Elasticsearch, cluster by cluster (index patterns with
  their indices and data streams, the templates, policies and pipelines that make them, the roles, role
  mappings, users and API keys that reach its data), its requests and the advisor's findings. Print it or
  download CSV. For a retired project, admins get **Delete script…**: the Kibana Dev Tools requests that would
  delete all of it, to read and run themselves. ES Manager never runs it.
- **Guides from Word**: **Import files…** takes Word documents (`.docx`). Headings, numbered steps, lists,
  tables, bold and italics, links, code and pictures become the guide; its title is the document's title (or
  first heading). The document stays with the guide (**Made from**) for readers to download, and goes with an
  export to another portal.
- Help: a new article for teams (**Change or retire a project**); the articles on projects, requests and
  guides cover the new pages, and the project tour shows the new buttons.

Upgrading from 1.3.0: as before (OPERATIONS.md, Upgrades). The migration (0013) adds the kind of a request,
the retired state of a project, and the guides' original files; it rewrites nothing.

## 1.3.0

**Help built in.**

- **Help** in the menu: 22 articles on how to use every page of the portal, in Hebrew and English. For teams:
  getting started, asking for Elasticsearch step by step (each field of the request explained), following a
  request, using what was set up, their projects and data, the guides, and common questions. For those who
  see the clusters: the fleet, the data catalog, activity, the advisor and the reports. For the DBA team:
  setting up a new environment's portal, clusters, reviewing and setting up requests, projects and owners,
  guides and runbooks, automations, audit logs, users and AD sign-in, and troubleshooting.
- **Tours** that point at the real buttons and fields of a page, one at a time: the portal, each step of a new
  request, a request, a project, the guides. Start one from an article (**Show me on the page**), from the
  **?** button at the top of every page (**Show me around this page**), or from the welcome card on the teams'
  start page.
- The **?** button also opens the help article for the page you are on.
- The articles are Markdown files shipped with the portal (and in the bundle's `docs/help` folder): they work
  offline and change with every upgrade. Your own guides stay in **Guides**.
- Hebrew fixes: the request buttons (start review, ask for changes, reject, cancel), the advisor rule
  settings, and some tooltips now show in Hebrew; a request's "rejected" status and the menu's "Help" have
  their own words.

Upgrading from 1.2.0: as before (OPERATIONS.md, Upgrades). No database change.

## 1.2.0

**Guides, runbooks and automations.**

- **Guides** for everyone who signs in: how to do things with Elasticsearch here, step by step (for example:
  open the firewall, then create the Logstash pipeline in Kibana with this configuration). **Runbooks** for the
  DBA team only (deploy a cluster, connect S3, install Metricbeat or Filebeat).
- Written in the portal in Markdown with a live preview: numbered steps, checklists readers tick as they go,
  code blocks with a Copy button, tables, notes and warnings, and screenshots pasted into the text (kept in the
  portal; nothing is loaded from elsewhere). Every save is a version that can be restored; search and
  categories; printing.
- Import your existing documentation: Markdown and text files, or a `.zip` of a folder with its pictures.
  Export everything as one `.zip` that another environment's portal imports as it is.
- Guides tagged with a way of writing data (`logstash`, `beats`, `kafka`, `fluent_bit`, `application`) show
  inside requests that write that way.
- **Automations** (admins): changes made from a few fields, with a dry run first, then applied with an account
  typed for the run, or downloaded as a Kibana Dev Tools script. Built in: access for an AD group like an
  existing role on other index patterns (the role is copied, then mapped to the group); read-only access for
  an AD group; an S3 snapshot repository; a lifecycle policy that rolls over and deletes. Admins make their own
  (fields and Elasticsearch requests with `{{field}}` placeholders). Every run is recorded and audited.
- The Elasticsearch account for applies (requests and automations) can be kept in the browser tab for 30
  minutes, so several applies in a row ask for it once. It is still never stored on the server.
- Hebrew: English words with symbols (`_source`, `@timestamp`, `orders-*`, `ldaps://`) now keep their order
  inside Hebrew sentences.

Upgrading from 1.1.0: as before (OPERATIONS.md, Upgrades). The database migrates by itself (revision 0012:
guides, their versions and pictures, automations and their runs).

## 1.1.0

**Hebrew and English, light and dark.**

- The whole portal in Hebrew (right to left) or English: every page, and everything the server writes (advisor
  findings and fixes, the change timeline, who did what, the onboarding recommendation, plan and guide, error
  messages). Elasticsearch terms stay in English inside Hebrew sentences; names, sizes, code and Dev Tools
  requests keep their left-to-right order.
- A light and a dark theme, charts included (dark chart colors checked for contrast and color blindness).
- Each person chooses in their menu (or on the sign-in page); the first time, the portal follows the browser's
  language and the computer's theme. The choice is kept in the account.
- Notifications (webhook, email) in the language chosen in Admin → Notifications.
- Nothing new is loaded from outside: translations and themes are part of the portal, which still runs fully
  offline.

Upgrading from 1.0.0: as before (OPERATIONS.md, Upgrades). The database migrates by itself (revision 0011: each
user's language and theme, and stored sentences kept as messages). Changes and findings recorded before the
upgrade show in English; findings are written again in the reader's language at the next advisor check
(within 15 minutes).

## 1.0.0

The first complete release: one portal per environment that shows every cluster, catalogs its data, tracks
who did what, takes teams' requests, and checks everything against best practices.

Since 0.2.0:

- **Data catalog**: field search, mapping history field by field, type conflicts, template versus actual
  (drift), field usage, disk usage per field, and an optional sample-document viewer (off unless enabled).
- **Projects and ownership**: projects, members, contacts and ownership rules; owners from `_meta`; unowned
  index patterns with likely owners; sign-in with Active Directory over LDAPS, with AD groups giving roles and
  project membership.
- **Requests**: a wizard for teams (fields from an example document), sizing and a recommended setup per cluster
  (data stream or alias, logsdb or TSDS, mapping, lifecycle, roles, API keys), review with capacity fit and
  overrides, dry run, apply with an account used once (or a Dev Tools / curl script), and a usage guide.
- **Who did what**: the clusters' security audit logs (Filebeat's module or raw lines) read every minute;
  requests per user and API key, security and admin changes, refused requests and failed sign-ins; the author of
  every change in the timeline.
- **Advisor**: 36 checks every 15 minutes with fixes to run in Kibana Dev Tools; acknowledge, suppress, tune per
  environment; webhook and email notifications.
- **Reports**: disk capacity forecast, growth, usage by project, request turnaround; CSV.
- **Hardening**: no set-user-id programs in the image; HSTS (behind HTTPS), Cross-Origin-Opener-Policy and
  Permissions-Policy headers; an optional outbound network policy (`networkPolicy.egressTo`); the collector no
  longer asks for document counts its read-only account may not read.
- **Checked**: 2 clusters of 10,000 indices stay responsive (`make scale-check`); 0.2.0 upgrades to 1.0.0 with
  its data, and a backup copied off the cluster restores (`make upgrade-test`); the image has an SBOM and a
  vulnerability scan in the bundle.

Upgrading from 0.2.0: transfer the bundle and run `install.sh` (or `helm upgrade`) with the same values. The
database migrates by itself (revisions 0004 to 0010). New and optional, set up in the portal when you want them:
audit-log streams (Admin → Audit logs, with the `esm_audit_reader` role on the cluster that holds the stream),
notifications, and AD sign-in. Take a backup first (OPERATIONS.md).

## 0.2.0

Collection of every registered cluster (health, nodes, indices, mappings, templates, policies, security
objects), the fleet and cluster pages, the data catalog with index patterns and their kinds, the change
timeline, history charts in a telemetry store; one portal per environment (its name and color on every page),
daily cleanup of old history, and the first air-gap bundle tested in kind under Pod Security "restricted".

## 0.1.0

The foundation: the portal with local accounts and roles, the database and its migrations, the image, the Helm
chart and the air-gap bundle.
