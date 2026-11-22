---
title: The fleet and a cluster
summary: Fleet overview: every cluster at a glance. A cluster's page: nodes, indices, templates, lifecycle, snapshots, security, settings.
audience: viewer
order: 110
---
## Fleet overview

The start page for the DBA team and viewers: one card for every cluster of this environment, refreshed every 30 seconds.

Each card shows the health (green, yellow, red), the Elasticsearch version, the license and when it expires, nodes, indices, size, documents, unassigned shards, how much is indexed, and when the cluster was last collected. **needs attention** marks a cluster that is not green, not reachable, or whose license expires soon.

## A cluster

Open a card for everything about the cluster:

| Tab | What it shows |
|---|---|
| **Overview** | Health, disk and heap of the fullest node, shards, charts of indexing and search over time |
| **Report** | Every index by system and pattern, with its project, the storage per month and the disk left: see [The cluster report](/help/cluster-report). **Scan now** collects the cluster at once |
| **Nodes** | Every node: roles, tier, version, disk, heap, CPU |
| **Indices** | Every index: health, documents, size, shards, lifecycle phase |
| **Data streams** | Every data stream, its backing indices and its template |
| **Templates** | Index and component templates, and which index patterns they make |
| **Lifecycle** | ILM policies, and indices in a lifecycle error |
| **Snapshots** | Snapshot repositories and their latest snapshots, SLM policies |
| **Security** | Users, roles, role mappings and API keys (with their expiry) |
| **Settings** | Cluster settings that differ from the defaults |

The cluster's activity (what changed and who did it) and its advisor findings are on its page too.

> [!NOTE]
> ES Manager reads the clusters with a read-only account, every 30 seconds to 15 minutes depending on what it reads. It never changes a cluster by itself.
