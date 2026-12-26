---
title: Rejected requests (HTTP 429)
summary: When a node's write or search queue is full, Elasticsearch rejects requests; clients must slow down, and the node must keep up.
category: resources
order: 40
---
## How you see it

Clients get HTTP 429 with `es_rejected_execution_exception` ("rejected execution … queue capacity"), or Logstash and Beats log retries.

## See where

```
GET _cat/thread_pool?v&h=node_name,name,active,queue,rejected,completed&s=rejected:desc
GET _nodes/stats/indexing_pressure?filter_path=nodes.*.name,nodes.*.indexing_pressure.memory.total
```

The rejected counters count from the node's start: compare two readings a few minutes apart to see if it still happens. (`indexing_pressure` is in 7.9 and newer.)

## Fix it

- **The node cannot keep up:** most rejections come with [High CPU](/troubleshooting/high-cpu) or [Heap pressure](/troubleshooting/heap-memory). Fix those first.
- **Bulk size:** about 5 to 15 MB per bulk request, and fewer clients writing in parallel.
- **Retries with backoff:** Logstash and Beats retry by themselves. Your own programs must retry 429s with a growing pause, not at once.
- **Spread the writes:** an index written by everyone with one primary shard puts all the work on one node. More primaries spread it.

> [!NOTE]
> Raising the thread pool queue sizes hides the problem and uses more heap. Elastic advises against it.
