---
title: A node's service stopped
summary: A node left the cluster because Elasticsearch stopped on its server: find out why, start it again, and check that the cluster recovers.
category: nodes
order: 10
---
## How you see it

- The cluster's page says **"1 of 3 nodes are not in the cluster"**: the health check counts the nodes every 5 minutes. After a **Nodes** scan, Activity names the node: **"Node … left the cluster"**.
- The cluster turns **yellow** (some replicas are missing) or **red** (a primary shard had no replica).
- In Kibana Dev Tools, `GET _cat/nodes?v` lists one node fewer.

## Quick recovery

On the node's server, as root:

```bash
systemctl status elasticsearch --no-pager
journalctl -u elasticsearch -n 200 --no-pager
tail -n 100 /var/log/elasticsearch/*.log
```

The log usually says why it stopped: look it up in the table below and fix that first. Then start the service:

```bash
systemctl start elasticsearch
systemctl status elasticsearch --no-pager
```

Elasticsearch takes a minute or two to start. Then, in Kibana Dev Tools:

```
GET _cat/nodes?v&h=name,ip,node.role,master,uptime
GET _cluster/health?wait_for_status=yellow&timeout=60s
GET _cat/recovery?v&active_only=true
```

The node is back when it is in `_cat/nodes`. Its shards come back by themselves: the health returns to green when the recovery is over (minutes to hours, depending on the data).

> [!WARNING]
> Read the log before starting the service again. Restarting in a loop without the cause fixed can fill the disk with logs and heap dumps.

## Why it stopped: what the log says

| In the log or the journal | The cause | What to do |
|---|---|---|
| `java.lang.OutOfMemoryError: Java heap space` | The heap filled up | See [Heap pressure and circuit breakers](/troubleshooting/heap-memory). The JVM leaves a heap dump (`*.hprof`) in `/var/lib/elasticsearch`: delete it to free the disk |
| `Killed process … (java)` in `dmesg -T`, or `status=9/KILL` | Linux killed it: the server ran out of RAM | The heap is at most half of the server's RAM (`/etc/elasticsearch/jvm.options.d/`). Look for other programs using memory (`free -h`, `top`) |
| `No space left on device` | The disk is full | `df -h`. Free space in the data path; old logs (`/var/log/elasticsearch/*.gz`) and heap dumps can go. See [Disk full](/troubleshooting/disk-full) |
| `failed to obtain node locks` | Another Elasticsearch process uses the same data path | `ps -ef \| grep -i [e]lasticsearch`: stop the extra one |
| `AccessDeniedException` | Files changed owner (for example edited or copied as root) | `chown -R elasticsearch:elasticsearch /var/lib/elasticsearch /var/log/elasticsearch`. Files in `/etc/elasticsearch` belong to `root:elasticsearch` and the group must read them |
| A keystore or certificate error (`keystore password`, `.p12`, `PKCS12`) | A certificate, or its password in the keystore, changed | `/usr/share/elasticsearch/bin/elasticsearch-keystore list`. See the runbook for replacing the node certificates |
| `max virtual memory areas vm.max_map_count [65530] is too low` | A bootstrap check | `sysctl -w vm.max_map_count=262144`, and the same line in a file in `/etc/sysctl.d/` so it stays after a reboot |
| `master not discovered` or `failed to join` | The node runs but cannot reach the others | Port 9300 between the nodes (firewall), `discovery.seed_hosts` and `cluster.name` in `elasticsearch.yml` |
| `start operation timed out` | systemd gave up before Elasticsearch finished starting | Check the log: it may still be starting. Raise `TimeoutStartSec` in a systemd override if it needs longer |

If the journal shows only that the service started and stopped, the reason is in `/var/log/elasticsearch/<cluster name>.log`.

## Make sure it starts after a reboot

```bash
systemctl is-enabled elasticsearch
systemctl enable elasticsearch
```

## If the server itself is down

- **Yellow:** every shard of the node had a replica elsewhere, so searches and writes go on. After one minute Elasticsearch starts copying new replicas to the other nodes. If the server will be back soon, wait longer before copying, so less data moves:

  ```
  PUT */_settings
  {
    "index.unassigned.node_left.delayed_timeout": "30m"
  }
  ```

- **Red:** a primary shard had no replica. Its data comes back with the node. Do not allocate an empty primary (`allocate_empty_primary`): it throws the data away. If the server is lost for good, restore those indices from a snapshot.

## A planned restart, not a crash

Before restarting a node on purpose, keep the replicas from being copied away, and put allocation back afterwards:

```
PUT _cluster/settings
{ "persistent": { "cluster.routing.allocation.enable": "primaries" } }
POST _flush
```

```
PUT _cluster/settings
{ "persistent": { "cluster.routing.allocation.enable": null } }
```

If the last step is forgotten, the cluster stays yellow: the page finds it under [The cluster is red or yellow](/troubleshooting/cluster-red-yellow), with an **Apply** button.
