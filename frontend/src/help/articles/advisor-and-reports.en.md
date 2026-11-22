---
title: The advisor and the reports
summary: Best-practice checks with fixes to run in Kibana, and the capacity, growth, usage and request reports.
audience: viewer
order: 140
---
## Advisor

Every 15 minutes ES Manager checks every cluster against best practices: shards, lifecycle and retention, mappings, index modes, resilience (health, replicas, disk, heap, snapshots, license, versions), security and ownership.

- **Findings**: what is wrong, why it matters, and how to fix it: Kibana Dev Tools requests to copy. ES Manager never runs them.
- Filter by status (**Open and acknowledged**, **Open**, **Acknowledged**, **Suppressed**, **Resolved**, **All**), severity, kind, cluster and project.
- A finding resolves by itself when the problem is gone, and opens again if it comes back.
- **Check now** runs the checks at once.

Admins can **Acknowledge** a finding (known, it stays listed) or **Suppress…** it for a while; in **Rules** they turn a check off, off in some environments, or change its thresholds. Findings also show on the cluster, index pattern and project pages.

## Reports

Every report downloads as **CSV**.

- **Capacity**: when each cluster's data nodes reach their low watermark (from the cluster's settings), at the pace its data grew in the last 30 days.
- **Growth**: the index patterns that grew most in the last 7 or 30 days.
- **Usage by project**: storage, shards, documents, indexing and search per project, and the requests the audit logs counted on each project's data.
- **Request turnaround**: how long requests wait for a first review, a decision, and their setup.
