---
title: The fleet and a cluster
summary: Fleet overview: every cluster at a glance. A cluster's page: nodes, indices, templates, lifecycle, snapshots, security, settings.
audience: viewer
order: 110
---
## Fleet overview

The start page for the DBA team and viewers: one card for every cluster of this environment, refreshed every 30 seconds from what the portal last read.

Each card shows the health (green, yellow, red), the Elasticsearch version, the license and when it expires, nodes, indices, size, documents, unassigned shards, how much is indexed, and when the cluster was last collected. **needs attention** marks a cluster that is not green, not reachable, or whose license expires soon.

## A cluster

Open a card for everything about the cluster.

**Scan**, above the tabs: ES Manager reads a cluster when you ask, so the clusters carry almost no load from the portal. One button per part: **Health**, **Nodes**, **Indices**, **Templates and settings**, **Security**, **Components**, **Field usage** (the heaviest), **Audit logs**, or **Scan everything** (all but field usage and the audit logs). Point at a button to see what it reads and when it last ran, and who pressed it. One scan at a time; its parts run one after another, and the page refreshes when it ends.

| Tab | What it shows |
|---|---|
| **Overview** | Health, disk and heap of the fullest node, shards, charts of indexing and search over time |
| **Report** | Every index by system and pattern, with its project, the storage per month and the disk left: see [The cluster report](/help/cluster-report). **Scan now** collects the cluster at once |
| **Nodes** | Every node: roles, tier, version, operating system, Java, CPUs, disk, heap, CPU use |
| **Servers and components** | Every server the cluster works with: its nodes and their OS, and what else runs or connects: Logstash, Beats (Filebeat, Metricbeat...), Kibana, Elastic Agent, each with its version. Its LLMs and models (inference endpoints, such as an OpenAI-compatible embedding service, and models loaded in it), what its index names show (Beats versions, stack monitoring), and other programs that connect. See below |
| **Indices** | Every index: health, documents, size, shards, lifecycle phase, search and indexing, and **Last used**: how long the scans saw no search and no write on it |
| **Data streams** | Every data stream, its backing indices and its template |
| **Templates** | Index and component templates, and which index patterns they make |
| **Lifecycle** | ILM policies, and indices in a lifecycle error |
| **Snapshots** | Snapshot repositories and their latest snapshots, SLM policies |
| **Security** | Users, roles, role mappings and API keys (with their expiry) |
| **Settings** | Cluster settings that differ from the defaults |

The cluster's activity (what changed and who did it) and its advisor findings are on its page too.

## Servers and components

Press **Components** (or **Scan nodes and components** on the tab). Everything comes from the Elasticsearch API: ES Manager never logs in to the servers.

- **Programs that connect** to a node in the last minutes are found by IP address. Logstash says its version. Beats 8 and 9 say only "a Beat": which one shows in the data or in the index names.
- **Beats in the data of the last hour**, by host name, with their version and the server's OS. This is also how servers that send through Logstash show up. It needs an optional role on the cluster that reads only the host, OS and Beat fields: see the cluster setup, section 8. Without it, the tab says so.
- **LLMs and models**: the cluster's inference endpoints (with the service and address they call) and the models loaded in machine learning nodes. Elasticsearch's own preconfigured endpoints are listed apart.

A Beat that is installed but sends nothing is not seen. A server seen once by address and once by name shows twice, as nothing links the two.

> [!NOTE]
> ES Manager reads the clusters with a read-only account, when someone scans them, and their health every 5 minutes. It never changes a cluster by itself. (Your administrator can switch to automatic collection: every 30 seconds to 15 minutes, depending on the part.)
