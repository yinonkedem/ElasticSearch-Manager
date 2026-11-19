---
title: Activity: what changed, and who did it
summary: Every change in every cluster with its author, what every user and API key does, and the audit events.
audience: viewer
order: 130
---
**Activity** has three tabs.

## Changes

Every change in every cluster, newest first: indices created and deleted, mappings, settings, aliases, templates, lifecycle policies, users, roles, keys, nodes joining and leaving, health. The **By** column says who made it, from the clusters' audit logs: a user or API key and where from, "via ES Manager", "Elasticsearch" itself (a rollover, for example), or "not in the audit log". Click a name to see what that account does.

## Who did what

Requests per user and API key over time: reads, writes, changes, refused requests and failed sign-ins; the data each one uses, and from which addresses.

## Audit events

Security changes, admin changes, refused requests and failed sign-ins, one by one, with filters.

> [!NOTE]
> **Who did what** and **Audit events** need the clusters' audit logs connected (Admin → Audit logs). The changes are found either way; their authors only with the audit logs.
