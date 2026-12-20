---
title: The advisor and the reports
summary: Best-practice checks with fixes to run in Kibana, and the capacity, growth, usage and request reports.
audience: viewer
order: 140
---
## Advisor

When an admin presses **Check now**, ES Manager checks every cluster against best practices, on what the scans of each cluster stored (the check itself does not read the clusters, so scan a cluster first to check it as it is now): shards, lifecycle and retention, mappings, index modes, resilience (health, replicas, disk, heap, snapshots, license, versions), security and ownership.

- **Findings**: what is wrong, why it matters, and how to fix it: Kibana Dev Tools requests to copy. ES Manager never runs them.
- Filter by status (**Open and acknowledged**, **Open**, **Acknowledged**, **Suppressed**, **Resolved**, **All**), severity, kind, cluster and project.
- A finding resolves by itself when the problem is gone, and opens again if it comes back.
- **Check now** (admins) runs the checks, then sends the notifications of what is new. Nothing runs by itself, unless your administrator chose automatic collection: then also every 15 minutes.

Two checks need the **Indices** scan to have run more than once, some time apart (once a week is enough):

- **Indices nobody uses**: index patterns with no search and no write for 30 days, their size, and requests to check, snapshot, delete or close them. A scan compares each index's search and write counters with the scan before; a counter starts again when a node restarts, so the quiet time counts only from the scans that saw it. A search over a wildcard that includes them (`logs-*`) counts as use.
- **Indices to force merge**: indices no one writes to any more (2 days) that still have many segments per shard. Never the index being written to, nor one a lifecycle policy already merges. The fix blocks writes, then merges each shard into one segment: run it outside busy hours, a few indices at a time.

Admins can **Acknowledge** a finding (known, it stays listed) or **Suppress…** it for a while; in **Rules** they turn a check off, off in some environments, or change its thresholds. Findings also show on the cluster, index pattern and project pages.

## Reports

Every report downloads as **CSV**.

- **Capacity**: when each cluster's data nodes reach their low watermark (from the cluster's settings), at the pace its data grew in the last 30 days.
- **Growth**: the index patterns that grew most in the last 7 or 30 days.
- **Usage by project**: storage, shards, documents, indexing and search per project, and the requests the audit logs counted on each project's data.
- **Request turnaround**: how long requests wait for a first review, a decision, and their setup.
