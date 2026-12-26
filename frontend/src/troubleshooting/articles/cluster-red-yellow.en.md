---
title: The cluster is red or yellow
summary: Some shards are not assigned. Find which ones and why, and fix the usual causes.
category: health
order: 10
---
## What the colors mean

- **Yellow:** every primary shard is assigned, some replicas are not. Searches and writes work, but one more node failure can lose data.
- **Red:** some primary shards are not assigned. Their indices cannot be fully searched or written to.

## See which shards and why

```
GET _cluster/health
GET _cat/shards?v&h=index,shard,prirep,state,node,unassigned.reason&s=state
GET _cluster/allocation/explain
```

Without a body, `allocation/explain` explains the first unassigned shard. For one shard:

```
GET _cluster/allocation/explain
{ "index": "my-index", "shard": 0, "primary": false }
```

On Elasticsearch 8.7 and newer, `GET _health_report` names the problem in plain words, with the fix.

## The usual causes

| What `unassigned.reason` or the explanation says | What to do |
|---|---|
| `NODE_LEFT` | A node left: see [A node's service stopped](/troubleshooting/node-down) |
| `cluster.routing.allocation.enable` is `primaries` or `none` | Allocation was left limited after a restart or an upgrade: put it back (below). The page finds it, with **Apply** |
| `ALLOCATION_FAILED`, "exceeded the maximum number of retries" | Fix what failed (the explanation says it), then retry: `POST _cluster/reroute?retry_failed=true`. The page offers it with **Apply** |
| "above the low watermark" or "high watermark" | Not enough disk: see [Disk full](/troubleshooting/disk-full) |
| "a copy of this shard is already allocated to this node" on a one-node cluster | A replica can never be on the same node as its primary: set replicas to 0 there, or add a node |
| "does not match index setting [index.routing.allocation…]" | An allocation filter on the index excludes every node: check it, and remove it |
| "too many shards [x] allocated to this node" | `index.routing.allocation.total_shards_per_node` is too low for the number of nodes |

Put allocation back to all:

```
PUT _cluster/settings
{
  "persistent": { "cluster.routing.allocation.enable": null },
  "transient": { "cluster.routing.allocation.enable": null }
}
```

No replicas on a one-node cluster:

```
PUT my-index/_settings
{ "index.number_of_replicas": 0 }
```

Remove an allocation filter that matches no node:

```
GET my-index/_settings?filter_path=*.settings.index.routing
PUT my-index/_settings
{ "index.routing.allocation.require._name": null }
```

> [!CAUTION]
> A red index whose primary is lost: never use `allocate_stale_primary` or `allocate_empty_primary` unless you accept losing data. Bring the node back, or restore the index from a snapshot.

## Watch it recover

```
GET _cat/recovery?v&active_only=true
GET _cluster/health?wait_for_status=green&timeout=120s
```
