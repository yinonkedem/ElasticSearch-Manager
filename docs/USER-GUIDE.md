# Using ES Manager

ES Manager shows every Elasticsearch cluster of one environment, the data in them, who uses them and how, takes
teams' requests for new data, and keeps the guides and runbooks for working with Elasticsearch here. It only
reads from your clusters, with a read-only account; it changes a cluster only when an admin applies an approved
request or runs an automation (or runs the script it gives).

The portal has this guide built in, in more detail: **Help** in the menu (in Hebrew and English), and the
**?** button at the top of every page, which opens the article for that page and can show you around it. The
same articles are in the bundle's `docs/help` folder.

## Who sees what

| Role | Sees | Does |
|---|---|---|
| **admin** (the DBA team) | Everything, the runbooks included | Registers clusters, reviews and sets up requests, assigns owners, acknowledges findings, writes guides and runbooks, runs automations, configures the portal |
| **viewer** | Everything except runbooks and automations, read-only | Looks |
| **developer** | Their projects, their index patterns, their requests, the guides | Asks for new data (requests) |

Roles come from local accounts or, with sign-in through Active Directory, from AD groups (Admin → Directory).
A developer belongs to the projects whose AD groups they are in.

The banner at the top shows the environment (for example **Production**): each environment has its own portal.
Next to it, the links to the other environments' portals (listed by the DBA team) open them in a new tab, on the
same kind of page: from the catalog, the other portal's catalog. You sign in there as usual; the portals never
connect to each other.

## Language and theme

The portal speaks **Hebrew** (right to left) and **English**, in a **light** or **dark** theme. The first time,
it follows your browser's language and your computer's light or dark setting. Change either in your menu (your
name, top corner: **Language**, **Theme**), or on the sign-in page; the choice is kept in your account, so it
follows you to other computers. **As in the browser** / **As on the computer** go back to following them.

Everything is translated, including what the server writes: advisor findings and their fixes, the change
timeline, who did what, the onboarding guide, and error messages. Elasticsearch terms (index, shard, mapping,
data stream, ILM, API key...) stay in English inside Hebrew sentences, and names, code and Dev Tools requests
always read left to right. Changes recorded before version 1.1 stay in English; everything after is in your
language. Downloaded scripts (Dev Tools, bash) keep English comments: terminals do not lay out Hebrew.

## Fleet

Every cluster: health, version and license, nodes, disk and heap of the fullest node, shards, and how much it
indexes and searches. A cluster that cannot be collected says why.

## A cluster

- **Scan**, above the tabs: ES Manager reads a cluster when you ask (by itself only its health, every 5 minutes),
  so the page shows the cluster as it was at its last scan. One button per part: **Health**, **Nodes**,
  **Indices**, **Templates and settings**, **Security**, **Components**, **Field usage** (the heaviest), **Audit
  logs**, and **Scan everything**. Each button says when it last ran and who pressed it.
- **Overview**: charts of the last hours to 90 days (from the telemetry store).
- **Nodes**: every node with its roles, version, operating system, Java, disk, heap and CPU.
- **Servers and components**: the cluster's servers and what else works with it, from the Elasticsearch API
  (ES Manager never logs in to the servers): Logstash, Beats and Kibana that connect, by address; the servers
  that sent Beats data in the last hour, with the Beat's version and the server's OS (needs an optional role,
  cluster setup section 8); its LLMs and models (inference endpoints and loaded models).
- **Report**: every index by **system** (the first word of its name) and **pattern** (the first two words): the
  cluster's health and disk, what is free before the low watermark (from the cluster's settings) and the time left
  at the measured growth, the share of storage by system, every pattern with its type, health, shards, documents,
  sizes, oldest and newest index and its project (click one for its indices), the storage per month or year of data,
  and the size ES Manager measured each day. A data stream is one pattern; in `logs-`, `metrics-` and `traces-`
  names, the system is the dataset's first word (`logs-orders.events-prod` is system `orders`). **Scan now**
  collects the cluster at once (the report refreshes when the scan ends); **Download HTML** gives the whole report
  as one page, in your language, that opens anywhere, also offline. Admins: **Link…** gives a system without a
  project to a project (a system rule), and **Naming rule…** sets the separators (`-` and `_`) and your own patterns.
- **Advisor**: its findings (see Advisor).
- **Nodes, Indices, Data streams**: what is there, with sizes, shards and lifecycle state.
- **Templates, Lifecycle, Snapshots, Security, Settings**: index and component templates, ILM policies,
  snapshot repositories and policies, users, roles, role mappings and API keys (with their expiry), and the
  cluster settings that differ from the defaults.
- **Activity**: every change in this cluster, and who made it.

## Data catalog

Every **index pattern** of every cluster: a data stream, a rollover alias, daily indices, or a single index.
Each shows its kind, index mode (standard, logsdb, time series), what it holds (logs, metrics, search data...),
size, documents, shards, its owner (project) and the advisor's findings.

On an index pattern's page:

- **Fields**: every field with its type, where it came from (the template, dynamic mapping, or Elasticsearch),
  how often searches used it, and how close the pattern is to its field limit.
- **Template**: the index template that applies and its component templates, and how the newest index differs.
- **History**: each version of the mapping, field by field, and the changes to the pattern and its template.
- **Disk usage**: how much disk each field takes (an admin starts it, one index at a time).
- **Sample documents** (when this portal allows it): a few documents, read live with an account you enter,
  never stored; sensitive-looking values are hidden.

**Field search** (top of the catalog) answers "which indices have the field `customer_id`, and with which type?".

## Projects

A project is a team's use of Elasticsearch: its people, contacts, criticality, and the index patterns it owns.
An index pattern belongs to a project because an admin assigned it, because its `_meta.project` names the
project (ES Manager's own setups always do), or because one of the project's ownership rules matches its name: a
pattern such as `orders-*`, or a **system** such as `orders` (every index whose first word is `orders`).
**Unowned** lists the patterns nobody owns, with likely owners. A project's page shows its patterns, growth,
credentials (roles, users and API keys that may use its data), people, rules, activity, and its findings.

Developers start on **My projects**.

- **Report**: everything the project has on Elasticsearch, cluster by cluster: its index patterns with their
  indices and data streams (documents, size, oldest and newest, lifecycle), the templates, lifecycle policies
  and pipelines that make them, the roles, role mappings, users and API keys that reach its data, its requests,
  and the advisor's findings. **Print** it or download **CSV**. Anyone in the project, viewers and admins read it.
- **Ask for a change** (anyone in the project, or an admin): a request that starts from what is set up now.
  Change fields, retention, volumes, readers, add a dataset, or ask for **New API keys**. The project's short
  name and the names of datasets already set up stay, and a change cannot remove a dataset. The last step and
  the request page show **What changes**. See Requests below for how the DBA team sets it up.
- **Retire the project…** (anyone in the project, or an admin): a request that says why the project stops and
  what the team wants for its data. Setting it up ends the project's access; **its data stays** (see below).

## Requests

How a team asks for Elasticsearch, and the DBA team sets it up:

1. **The team** (developer) fills in **New request**: the project and its people; each dataset with an example
   document (ES Manager suggests the fields and their types), how much data per day or in total, how long to keep
   it; who writes and who reads. The draft is saved at every step; **Send for review** when complete.
2. **The DBA team** opens it (Requests → To review): **Review** ranks the clusters by how well the data fits
   (disk below the 85% watermark, shards), shows the recommended setup (data stream or index with an alias,
   index mode, mapping, lifecycle, roles, API keys) and why, and lets you change it. Approve, ask for changes,
   or reject; the **Conversation** keeps every comment.
3. **Setup** (admins): **Dry run** compares each step with the cluster (create, update, unchanged, exists, or
   conflict). **Apply…** runs it with an admin account you enter; the server uses it for that apply only and
   never stores it. **Keep it in this tab for 30 minutes** (on by default) saves typing it again for the next
   applies on the same cluster: it stays in that browser tab's memory only, and reloading the page or signing
   out forgets it. New API keys are shown once (copy them then). Or **Download script** (Kibana Dev Tools or
   bash) and run it yourselves, then press **Check the cluster**: ES Manager marks the request set up when
   everything is there.
4. **Guide**: the team's own instructions: where to write, with which key, how to search, and the portal's
   guides for the way they write their data (a guide tagged `logstash` shows for requests written by Logstash).

**Change requests** go through the same steps, with the DBA team's earlier choices kept. The plan updates only
what differs: the dry run shows the rest **unchanged**, and a step adds new fields to the data being written now
(`PUT <name>/_mapping`; for a data stream, its write index). API keys are made only when the team asks for new
ones; the keys they have stay valid until they expire or you invalidate them. A field that changes its type
takes effect from the next index (a rollover); behind an alias, that needs a reindex, which you do by hand.

**Retire requests**: on **Review**, choose the cluster and **Approve**; then **Setup** as usual. The plan
invalidates the API keys ES Manager made for the project and removes the role mappings and roles it made
(others are left as they are, and the dry run says so). **Nothing is deleted from the data**: indices, data
streams, templates, policies and pipelines stay. A retire request ends the access on one cluster: **Review**
lists where ES Manager last saw the project's access, and a project with access on more than one cluster needs
a retire request for each. The project shows **retired** when no cluster has its access, and then takes no new
requests.

**Deleting a retired project's data** is the DBA team's decision. The project's **Report** gives admins
**Delete script…**: the Kibana Dev Tools requests that delete its data streams, indices, templates, policies,
pipelines and remaining access. Read every line, take a snapshot if anyone may still need the data, and run it
yourselves. ES Manager never runs it.

## Guides and runbooks

**Guides** show how to do things with Elasticsearch here, step by step: for example, before sending data with
Logstash, open a firewall rule, then create the pipeline in Kibana with this configuration. Everyone who signs
in reads them. **Runbooks** are the DBA team's own procedures (deploy a cluster, connect S3, install Metricbeat
or Filebeat): only admins see them.

- **Guides** in the menu: search, categories, and each guide with its contents on the side. Checklists
  (`- [ ]`) can be ticked as you go; the ticks stay in your browser. **Print** gives a clean page.
- **New guide** (admins): write in the **Visual** editor, the page as readers will see it, with a toolbar like
  a word processor's: headings, bold, italic, strikethrough, code, links (Ctrl+K or ⌘K), bulleted lists,
  numbered steps, checklists, notes, tips and warnings, code blocks (readers get a Copy button), tables (add or
  delete rows and columns) and lines. Markdown signs work as you type (`## ` makes a heading, `- ` a list). Or
  choose **Markdown** to write Markdown on the left and see the page on the right; both write the same guide,
  and your browser remembers the last choice. Paste a screenshot, drop a picture, or add one with the toolbar:
  pictures are kept in the portal. **Who reads it**: everyone (a guide) or the DBA team only (a runbook).
- Guides are kept as Markdown whichever way they are written, so versions, search, export and import work the
  same. A guide whose Markdown the visual editor would write differently (rare, such as a web address with `>`
  in it, in italics) opens in Markdown and says where.
- **Tags** `logstash`, `beats`, `kafka`, `fluent_bit` or `application` show the guide inside requests that write
  their data that way.
- Every save is a version: **Versions** shows them, and **Restore this version** brings one back (as a new
  version; nothing is lost). If someone else saved while you were editing, the portal says so instead of
  overwriting their text.
- **Import files…** takes Word documents (`.docx`), Markdown (`.md`) and text (`.txt`) files, or a `.zip` of a
  folder with its pictures. A Word document becomes a guide with its headings, numbered steps, lists, tables,
  bold and italics, links, code and pictures; its title is the document's title (or its first heading). The
  document itself stays with the guide: readers download it from **Made from**, and admins may remove it (the
  guide stays). In Markdown files the first `# heading` becomes the title. A folder becomes the category, and
  pictures the text links to are stored with it. Imported files are runbooks unless you choose otherwise.
  Hebrew text files saved on Windows are read correctly. Old Word files (`.doc`): save them as `.docx` first.
- **Export all (.zip)** gives every guide and runbook with its pictures. Import that file in another
  environment's portal to have the same guides there (**Update guides that have the same short name** updates
  them instead of adding copies).

## Runbooks from git

**Runbooks** (admins only) shows the DBA team's runbooks, scripts and templates as they are in your git
repository. The portal cannot reach git, so they come in two ways: **with ES Manager** (each version carries a
copy of the repository, and a new portal starts with it), or as a .zip of the repository that you bring in.

- **In git**, a runbook is a Markdown file that starts with a header:
  ```yaml
  ---
  topic: Filebeat          # runbooks with the same topic are grouped together
  platform: vms            # vms or kubernetes (without it: the folder, rhel-vms/ or kubernetes/)
  kind: runbook            # runbook (steps), explainer, reference, or troubleshooting
  order: 6                 # place in the list (optional)
  ---
  ```
  Its title is the first `# heading`. Markdown without a `topic` (a README) stays in git. A Hebrew version sits
  next to it as `<name>.he.md` (only `topic:` in its header): the portal shows the two as one runbook with an
  **English / עברית** switch, remembered in the browser. The scripts (`.sh`,
  `.py`, `.ps1`), templates (`.yaml` with `${VARIABLES}`), the variables file (`env.example.sh`) and settings
  files in the runbook's folder and its subfolders come with it; a folder called `archive` does not.
- **Import from git**: choose the .zip (on GitHub: **Code → Download ZIP**), **Check**, read what is new,
  changed, removed or unchanged, then **Apply**. Do it in each environment's portal. Every change is a version
  (**Versions**); a runbook that left the repository is kept as removed, never deleted.
- **Runbooks that come with ES Manager**: after an upgrade of ES Manager, **Runbooks** says when its copy brings
  new or updated runbooks and scripts. **Review and import** shows what would change, then **Apply**. The same
  copy is the first choice under **Import from git**. A runbook you imported from a newer .zip is not offered
  back as an update, but the check lists it as changed: keep the newer one by not applying, or import that .zip
  again afterwards.
- **Runbooks** tab: a card per topic, with an option for each platform (**On Kubernetes**, **On VMs**), and
  which platform is not written yet. A runbook opens with its steps on the side; tick them as you go (your
  browser remembers them). The switch under the title opens the same topic on the other platform. Links to
  other runbooks and to scripts open in the portal.
- **Your values**: fill in the runbooks' variables (`HARBOR`, `CLUSTER`, ...) once. Every command then shows
  them, highlighted and ready to copy. They belong to this portal, so each environment has its own. Passwords
  and keys are never kept; values worked out on the server (`$(kubectl ...)`) are shown, not filled in.
  **Download env.sh** gives every variable with your values, to load with `. ./env.sh`.
- **Scripts and files**: a script shows what it does (its opening comment), fields for its arguments, and the
  command that runs it with the variables it needs. The portal never runs scripts. A template shows **With
  your values** or **As in git**, and **Download** saves it as shown.

## Automations

**Admin → Automations**: changes you make often, from a few fields, with a dry run first. For example: an AD
group needs the same access as your read-only role, on other index patterns; you only type the AD group and the
patterns.

Built in:

| Automation | You fill in | It makes |
|---|---|---|
| **Access for an AD group, like an existing role** | the role to copy, the new role's name, index patterns, the AD group | a copy of the role for the new patterns (every index privilege, plus its cluster and Kibana privileges), and a role mapping that gives it to the group |
| **Read-only access for an AD group** | the role's name, index patterns, the AD group | a role with `read` and `view_index_metadata` on the patterns, and its role mapping |
| **Snapshot repository on S3** | name, bucket, S3 client, folder | the repository (the bucket's keys go in the nodes' keystore first) |
| **Lifecycle policy: roll over, then delete after some days** | name, rollover size and age, days | the ILM policy |

The fixes of the Troubleshooting page are built-in automations too: **Remove the disk write block from indices**,
**Retry shards that failed to allocate**, **Switch shard allocation back on**, **Retry the failed lifecycle step**,
**Clear the fielddata cache**, **Cancel a running search or task** and **Take a snapshot now with a policy**.

To run one: choose the cluster, fill in the fields, **Dry run** (with the portal's read-only account: each step
says create, update and what, unchanged, or cannot check), then **Apply…** with an Elasticsearch account that
may make the changes, or **Download script** for Kibana Dev Tools. Steps already as wanted are skipped; a
failed step stops the steps after it. **Run history** shows who ran what, where, with which account, and the
result; every run is also in the portal audit log.

**New automation** makes your own: fields (text, a name, index patterns, an AD group, a role on the cluster, a
number, a choice from a list, or a secret such as a new user's password) and steps (Elasticsearch requests, PUT, POST or GET, or "copy a role"). Write
`{{key}}` where a field goes, in the path or in the body; a list field written alone (`"{{patterns}}"`) becomes
the list. Values only ever fill in those places: they cannot change the request around them. A secret goes to
Elasticsearch for the run and nowhere else: the dry run, the run history and the audit log show `********`, and
a downloaded script has `<field>` in its place for you to fill in. To change a built-in automation, **Copy to
change** it.

## Troubleshooting

**Troubleshooting** in the menu (admins) holds the common Elasticsearch problems, one page each: a node whose
service stopped, a red or yellow cluster, a full disk with indices blocked for writes, heap pressure and circuit
breakers, a busy CPU and slow searches, rejected requests, lifecycle errors, too many fields, too many shards,
failing snapshots, and a cluster ES Manager cannot reach. Each page says how to see the problem, its usual causes
and how to fix each one, in Kibana Dev Tools or on the servers (written for RPM installs on RHEL).

The list starts with what the last scans found, and on which clusters. It runs the advisor's checks for these
problems over what the scans stored, with the thresholds of **Advisor → Rules** (also for a check switched off
there): opening the page asks no cluster anything. Each finding says which scan it is from and how long ago, and
brings that cluster's commands with its index and node names. For a node that left: its server, and the first
commands to run there as root (ES Manager never connects to the servers). **Apply** opens the built-in automation
that fixes it, with the cluster and the fields filled in: a dry run first, then an admin account for that run.

The health check, every 5 minutes, also counts the nodes: when fewer answer than the last **Nodes** scan saw, the
cluster's page says so in red and Activity records it once, and again when they are all back. A **Nodes** scan
names the missing node.

Your team's own entries show on the page too: guides with the tag `troubleshooting`, and runbooks whose header
says `kind: troubleshooting`.

## Activity

- **Changes**: every change in every cluster (indices, mappings, settings, aliases, templates, policies, users,
  roles, keys, nodes, health), newest first, and **By**: who made it, from the clusters' audit logs ("from
  172.19.0.1", "via ES Manager", "Elasticsearch (rollover)", or "not in the audit log"). Click a name to see what
  that account does.
- **Who did what**: requests per user and API key over time (reads, writes, changes, refused, failed sign-ins),
  the data each uses, and from where.
- **Audit events**: security changes, admin changes, refused requests and failed sign-ins, one by one.

Who did what needs the clusters' audit logs connected (Admin → Audit logs).

## Advisor

When an admin presses **Check now**, ES Manager checks each cluster against best practices, on what the scans
stored (the check does not read the clusters; scan a cluster first to check it as it is now): shards, lifecycle
and retention,
mappings, index modes, resilience (health, replicas, disk, heap, snapshots, license, versions), security and
ownership. Each finding says why it matters and how to fix it, as Kibana Dev Tools requests to copy: ES Manager
never runs them.

- A finding **resolves** by itself when the problem is gone, and **reopens** if it comes back.
- Admins **acknowledge** a finding (we know, it stays listed) or **suppress** it for a time (it leaves the list
  and notifications; it opens again when the time is up).
- **Rules**: turn a check off, off in some environments, or change its thresholds (admins).
- Findings also show on the cluster, index pattern and project pages.

Two checks need the **Indices** scan to have run more than once, some time apart:

- **Indices nobody uses**: index patterns with no search and no write for 30 days, with requests to check,
  snapshot, delete or close them. Every Indices scan compares each index's search and write counters with the
  scan before; a counter starts again when a node restarts, so the quiet time counts only from the scans that saw
  it. A search over a wildcard that includes an index (`logs-*`) counts as use.
- **Indices to force merge**: indices no longer written to (2 days) that still have many segments per shard,
  except the index being written to and indices a lifecycle already merges. The fix blocks writes and merges each
  shard into one segment; run it outside busy hours, a few indices at a time.

The cluster's **Indices** tab shows each index's **Last used** as the scans saw it.

## Reports

Each report downloads as CSV.

- **Capacity**: when each cluster's data nodes reach their low watermark (from the cluster's settings), at the pace
  its data grew in the last 30 days.
- **Growth**: the index patterns that grew most in 7 or 30 days.
- **Usage by project**: storage, shards, documents, indexing and search, and the requests the audit logs counted
  on each project's data.
- **Request turnaround**: how long requests wait for a first review, a decision, and their setup.

## Admin

- **Clusters**: register a cluster with **Test connection** (which features the account allows); the CA, TLS
  checking and an optional sample-viewer account per cluster.
- **Environments**: the environments clusters belong to, and the **Portals of the other environments**: their
  addresses, shown as links at the top of every page.
- **Telemetry store**: the cluster that keeps the history behind the charts and the audit-log results.
- **Audit logs**: where each environment's audit data stream is (Test, then Connect).
- **Notifications**: a webhook and/or email for new findings, in the language you choose for them.
- **Automations**: changes made from a few fields (above).
- **Users**: local accounts; **Directory (AD)**: sign-in with Active Directory and which groups give which role.
