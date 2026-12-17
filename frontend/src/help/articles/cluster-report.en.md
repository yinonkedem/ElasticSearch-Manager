---
title: The cluster report
summary: Every index of a cluster by system and pattern, with its project, the storage per month, the disk left before the watermark, Scan now, and the report as one HTML page.
audience: viewer
order: 112
---
A cluster's **Report** tab (its page in **Fleet**) shows everything the cluster holds, grouped the way your index names are built:

- The **system** of an index is the first word of its name, its **subsystem** the second (a number at its end is dropped): `aaa_xxx_2024.01.01`, `aaa_xxx-eu` and `aaa_xxx01` are system `aaa`, pattern `aaa_xxx*`.
- A **data stream** is one pattern, under its own name. For Elastic's names (`logs-…`, `metrics-…`, `traces-…`) the system is the first word of the dataset: `logs-orders.events-prod` belongs to system `orders`, with the project's other indices.
- Internal indices (names starting with a dot) are left out, unless the naming rule takes them in.

## What it shows

- **Totals**: systems, patterns, indices, shards, the size with and without replicas, documents.
- **Cluster health and disk**: health, shards, the disk of each data node, what is free before the low watermark, and the time left at the pace the stored data grew in the last 30 days. The watermark comes from the cluster's own settings; from Elasticsearch 8.5, a large disk keeps at most 200 GB free.
- **Share of storage**, by system or by pattern. Click one to show it in the table.
- **Patterns**: each with its type (daily, monthly, rollover, data stream…), health, indices, shards, documents, sizes, share, oldest and newest index, and its **project**. **Group by system** puts the patterns of a system together. Click a pattern to list its indices; **CSV** downloads what the table shows.
- **Storage growth**: the size of the data of each month (or year), by the date in an index's name, or when it was created. Only indices that exist today count: after retention deleted old data, older months look smaller.
- **Measured size over time**: the cluster's size as ES Manager measured it each day. It needs the telemetry store.

## Scan now

The report is built from what ES Manager last read from the cluster: by default, when someone scanned it. **Scan now** reads the cluster at once (everything but field usage and the audit logs), like **Scan everything** above the tabs; the report refreshes by itself when the scan ends, usually in seconds. A scan only reads from the cluster.

## The report as one page

**Download HTML** gives the report as one page, in your language: it opens in any browser, also without the portal or a network, to send or to keep. It has the same table, filters, CSV and charts.

## Systems and projects (admins)

A pattern's project is decided the usual way (an admin's choice, `_meta`, rules: see [Projects, owners and AD groups](/help/admin-projects)). When a system has no project, **Link…** gives it to one, or to a new project of the same name. That adds a **system rule** to the project: it owns every index whose first word is that system, on every cluster of this portal, now and later. Index patterns an admin assigned, or whose `_meta` names a project, keep their owner.

**Naming rule…** sets the characters between the words (`-` and `_`), your own patterns (indices that match one are one pattern, whatever their names say: for example `aaa_legacy*`), and whether internal indices count. Every cluster's report, and the system rules, follow it.

## Without the portal

The same report runs on any host with Python 3.6 or later, with nothing to install: `tools/es_index_report.py` in the bundle (OPERATIONS.md, "The cluster report without the portal").
