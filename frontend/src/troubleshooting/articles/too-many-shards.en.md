---
title: Too many shards
summary: New indices cannot be created because the cluster reached its shard limit (1,000 per data node by default).
category: health
order: 20
---
## How you see it

Writes or index creation fail with:

```
this action would add [2] shards, but this cluster currently has [999]/[1000] maximum normal shards open
```

Many small shards also use heap on every node and slow the cluster down.

## See where the shards are

```
GET _cluster/health?filter_path=active_shards,unassigned_shards,number_of_data_nodes
GET _cluster/settings?include_defaults=true&filter_path=*.cluster.max_shards_per_node
GET _cat/indices?v&h=index,pri,rep,docs.count,pri.store.size&s=pri.store.size:asc
```

The last one lists the smallest indices first: dozens of tiny daily indices are the usual cause. The Advisor's **Shards** checks and **Reports → Capacity** show the same per index pattern.

## Fix it

1. **Delete what is no longer needed** (take a snapshot first if in doubt): `DELETE old-logs-2025.*`
2. **Fewer replicas on data you can restore:** `PUT old-logs-*/_settings { "index.number_of_replicas": 0 }`
3. **Bigger, fewer indices:** roll over by size (a data stream with a lifecycle policy, about 10 to 50 GB per primary shard) instead of one index per day. Merge old daily indices into monthly ones with `_reindex`, or shrink them.
4. **Fewer primaries per index:** `number_of_shards` in the template; one primary is enough for most indices under 50 GB.

As a stopgap only, raise the limit, and put it back once the shards are fewer:

```
PUT _cluster/settings
{ "persistent": { "cluster.max_shards_per_node": 1200 } }
```
