---
title: Troubleshooting Elasticsearch
summary: The Troubleshooting page: common Elasticsearch problems, where the last scans found them, the commands for that cluster, and fixes to apply.
audience: admin
order: 257
---
**Troubleshooting** in the menu holds the common Elasticsearch problems: a node whose service stopped, a red or yellow cluster, a full disk, heap pressure, a busy CPU, rejected requests, lifecycle errors, too many fields or shards, failing snapshots, and a cluster ES Manager cannot reach.

[Open Troubleshooting](/troubleshooting)

## Where the scans found it

At the top, the page says which problems the last scans found, and on which clusters. It reads only what the scans stored, with the thresholds under **Advisor → Rules**: opening the page sends no request to the clusters. Each finding says which scan it comes from and how long ago: scan the cluster again for its state now.

## One problem

Each problem has its own page:

- **On your clusters:** each cluster where it was found, with its own commands for Kibana Dev Tools (index and node names filled in).
- For a node that left the cluster: the server to check and the first commands to run there, as root. ES Manager never connects to the servers: copy them into your terminal.
- **Apply:** when a built-in automation fixes it (remove a disk block, retry failed shards, switch allocation back on, retry a lifecycle step, clear the fielddata cache, cancel a task, take a snapshot now), the button opens it with the cluster and the fields filled in. It runs as every automation does: a dry run first, then an admin account you type for that run only, never stored, and recorded in the run history and the portal audit log.
- Below: how to see the problem, its usual causes, and how to fix each one.

## A node missing

The health check every 5 minutes counts the cluster's nodes. When fewer answer than the last **Nodes** scan saw, the cluster's page shows it in red, and Activity records it once (and again when they are all back). A **Nodes** scan then names the missing node and its server.

## Your team's entries

Guides with the tag `troubleshooting`, and runbooks whose header says `kind: troubleshooting`, show on the page too, under **Your team's entries**.
