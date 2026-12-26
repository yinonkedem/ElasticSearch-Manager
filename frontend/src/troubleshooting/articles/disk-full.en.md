---
title: Disk full: indices blocked for writes
summary: Past the disk watermarks a node takes no new shards, then moves shards away, and at 95% every index on it becomes read-only.
category: resources
order: 10
---
## How you see it

- Writes fail with `FORBIDDEN/12/index read-only / allow delete (api)` or `TOO_MANY_REQUESTS/12/disk usage exceeded flood-stage watermark`.
- Shards stay unassigned with "the node is above the low watermark".

The thresholds, by default: **85%** (low: no new shards on the node), **90%** (high: shards move away), **95%** (flood stage: every index with a shard on that node is blocked for writes).

## See the disk of each node

```
GET _cat/allocation?v&s=disk.percent:desc
GET _cat/indices?v&h=index,pri,rep,store.size&s=store.size:desc
```

On a server, to see what takes the space:

```bash
df -h /var/lib/elasticsearch
du -sh /var/lib/elasticsearch /var/log/elasticsearch
find /var/lib/elasticsearch -name '*.hprof' -size +100M
```

## Fix it

1. **Free disk space first.** Delete indices that are no longer needed (`DELETE old-logs-2025.*`, after a snapshot if in doubt), remove old heap dumps and compressed logs on the server, or set fewer replicas on old indices. Adding disk or nodes is the lasting fix.
2. **Remove the write block.** Since 7.4 Elasticsearch removes it by itself once the node is back under the high watermark. To remove it at once (it comes back if the disk is still that full):

   ```
   PUT */_settings?expand_wildcards=all
   { "index.blocks.read_only_allow_delete": null }
   ```

   The page finds the blocked indices of each cluster, and **Apply** removes the block from exactly those.

> [!NOTE]
> `index.blocks.write` is a different block: someone set it on purpose (for example before a force merge). The fix above leaves it alone.

## Buying time

Raising the watermarks only postpones the problem. If you must, raise them a little, and put them back once there is space:

```
PUT _cluster/settings
{
  "persistent": {
    "cluster.routing.allocation.disk.watermark.low": "90%",
    "cluster.routing.allocation.disk.watermark.high": "95%",
    "cluster.routing.allocation.disk.watermark.flood_stage": "97%"
  }
}
```

```
PUT _cluster/settings
{
  "persistent": {
    "cluster.routing.allocation.disk.watermark.low": null,
    "cluster.routing.allocation.disk.watermark.high": null,
    "cluster.routing.allocation.disk.watermark.flood_stage": null
  }
}
```

## So it does not happen again

A lifecycle policy that deletes old data, and **Reports → Capacity**, which shows what grows and when the disk will be full.
