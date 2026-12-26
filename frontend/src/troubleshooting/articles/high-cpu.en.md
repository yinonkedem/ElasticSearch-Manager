---
title: High CPU and slow searches
summary: A node whose CPU stays nearly full answers slowly and queues requests: see what it is doing, and cancel a runaway search.
category: resources
order: 30
---
## See it

```
GET _cat/nodes?v&h=name,cpu,load_1m,heap.percent&s=cpu:desc
GET _nodes/hot_threads
GET _cat/thread_pool/search,write?v&h=node_name,name,active,queue,rejected
```

`hot_threads` shows what the busiest threads do. Usually it is searches (`search`), indexing (`write`, `bulk`) or merges (`Lucene Merge Thread`).

## Find and cancel a long search

```
GET _tasks?actions=*search*&detailed&group_by=none
```

Look at `running_time_in_nanos` and `description` (the query). The task id is the `node:number` before it. Cancel it:

```
POST _tasks/oTUltX4IQMOUUVeiohTt8A:12345/_cancel
```

The page offers this with **Apply** for a node with a busy CPU: you type the task id.

If clients send an `X-Opaque-Id` header, it shows in the task and tells you who sent the search.

## Find the slow searches over time

The search slow log writes searches slower than a threshold to `/var/log/elasticsearch/*_index_search_slowlog.json`:

```
PUT my-index/_settings
{ "index.search.slowlog.threshold.query.warn": "5s", "index.search.slowlog.threshold.query.info": "2s" }
```

## Heavy indexing and merges

When `hot_threads` shows merges, the node is busy writing. A longer refresh on write-heavy indices helps:

```
PUT my-logs-*/_settings
{ "index.refresh_interval": "30s" }
```

## One node busier than the others

```
GET _cat/shards?v&h=index,shard,prirep,node,store&s=node
```

If one node holds the busiest shards, spread them: more primaries for the busiest index, or `index.routing.allocation.total_shards_per_node`. The Advisor's **Shards** checks show an imbalance.
