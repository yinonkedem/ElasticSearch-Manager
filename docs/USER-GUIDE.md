# Using ES Manager

ES Manager shows every Elasticsearch cluster of one environment, the data in them, who uses them and how, and
takes teams' requests for new data. It only reads from your clusters, with a read-only account; it changes a
cluster only when an admin applies an approved request (or runs the script it gives).

## Who sees what

| Role | Sees | Does |
|---|---|---|
| **admin** (the DBA team) | Everything | Registers clusters, reviews and sets up requests, assigns owners, acknowledges findings, configures the portal |
| **viewer** | Everything, read-only | Looks |
| **developer** | Their projects, their index patterns, their requests | Asks for new data (requests) |

Roles come from local accounts or, with sign-in through Active Directory, from AD groups (Admin → Directory).
A developer belongs to the projects whose AD groups they are in.

The banner at the top shows the environment (for example **Production**): each environment has its own portal.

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

- **Overview**: charts of the last hours to 90 days (from the telemetry store).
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
project (ES Manager's own setups always do), or because one of the project's ownership rules matches its name.
**Unowned** lists the patterns nobody owns, with likely owners. A project's page shows its patterns, growth,
credentials (roles, users and API keys that may use its data), people, rules, activity, and its findings.

Developers start on **My projects**.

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
   conflict). **Apply…** runs it with an admin account you enter for that apply only; new API keys are shown once
   (copy them then). Or **Download script** (Kibana Dev Tools or bash) and run it yourselves: ES Manager checks
   the cluster every 5 minutes and marks the request set up.
4. **Guide**: the team's own instructions: where to write, with which key, how to search.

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

Every 15 minutes ES Manager checks each cluster against best practices: shards, lifecycle and retention,
mappings, index modes, resilience (health, replicas, disk, heap, snapshots, license, versions), security and
ownership. Each finding says why it matters and how to fix it, as Kibana Dev Tools requests to copy: ES Manager
never runs them.

- A finding **resolves** by itself when the problem is gone, and **reopens** if it comes back.
- Admins **acknowledge** a finding (we know, it stays listed) or **suppress** it for a time (it leaves the list
  and notifications; it opens again when the time is up).
- **Rules**: turn a check off, off in some environments, or change its thresholds (admins).
- Findings also show on the cluster, index pattern and project pages.

## Reports

Each report downloads as CSV.

- **Capacity**: when each cluster's disks reach 85% at the pace its data grew in the last 30 days.
- **Growth**: the index patterns that grew most in 7 or 30 days.
- **Usage by project**: storage, shards, documents, indexing and search, and the requests the audit logs counted
  on each project's data.
- **Request turnaround**: how long requests wait for a first review, a decision, and their setup.

## Admin

- **Clusters**: register a cluster with **Test connection** (which features the account allows); the CA, TLS
  checking and an optional sample-viewer account per cluster.
- **Environments**: the environments clusters belong to.
- **Telemetry store**: the cluster that keeps the history behind the charts and the audit-log results.
- **Audit logs**: where each environment's audit data stream is (Test, then Connect).
- **Notifications**: a webhook and/or email for new findings, in the language you choose for them.
- **Users**: local accounts; **Directory (AD)**: sign-in with Active Directory and which groups give which role.
