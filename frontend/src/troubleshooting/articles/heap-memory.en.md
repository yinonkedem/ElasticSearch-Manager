---
title: Heap pressure and circuit breakers
summary: A nearly full heap makes a node slow, makes it reject requests with circuit_breaking_exception (HTTP 429), and can make it stop.
category: resources
order: 20
---
## How you see it

- Requests fail with `circuit_breaking_exception` ("[parent] Data too large"), HTTP 429.
- A node's heap stays above 85% on its chart, searches get slow, and the log shows long garbage collections (`[gc][…] overhead`).
- In the worst case the node stops with `OutOfMemoryError`: see [A node's service stopped](/troubleshooting/node-down).

## See it

```
GET _cat/nodes?v&h=name,heap.percent,heap.max,ram.percent,cpu
GET _nodes/stats/breaker?filter_path=nodes.*.name,nodes.*.breakers.*.tripped,nodes.*.breakers.*.estimated_size
GET _cat/fielddata?v&s=size:desc
```

## The usual causes

- **Too many shards:** every shard holds memory. See [Too many shards](/troubleshooting/too-many-shards).
- **Heavy searches:** aggregations with a large `size`, `terms` on fields with many values, or huge result pages. See [High CPU and slow searches](/troubleshooting/high-cpu) to find and cancel them.
- **Fielddata:** sorting or aggregating on a `text` field loads it all into the heap. Use a `keyword` field instead.
- **Huge bulk requests:** keep bulks to about 5 to 15 MB.

## Quick relief

Free the fielddata cache (it fills again with the same searches, so fix the cause too):

```
POST _cache/clear?fielddata=true
```

The page offers it with **Apply** for a node with heap pressure.

## The heap size

The heap is set in `/etc/elasticsearch/jvm.options.d/` (for example a file `heap.options`): `-Xms` and `-Xmx` the same, at most half of the server's RAM, and at most about 31 GB. Check what each node runs with:

```
GET _nodes/jvm?filter_path=nodes.*.name,nodes.*.jvm.mem.heap_max_in_bytes
```

Changing it needs a restart of the node: one node at a time (see the planned restart in [A node's service stopped](/troubleshooting/node-down)).
