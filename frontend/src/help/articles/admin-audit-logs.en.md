---
title: Connect the audit logs
summary: Who did what: the telemetry store, the clusters' audit logs, shipping them, and connecting each stream.
audience: admin
order: 270
---
"Who did what" comes from the clusters' security audit logs (Platinum and Enterprise licenses). ES Manager reads them when someone presses **Audit logs** on the cluster's page that stores them (or every minute, with automatic collection), counts requests per user and API key, keeps the important events, and names the author of every change.

## 1. The telemetry store

**Admin → Telemetry store** first: the cluster where ES Manager keeps the history behind the charts, and the audit-log results. Set the **Name prefix**, **Replicas**, **Full detail for (days)** and **Keep history for (days)**, then **Test, prepare and save**.

## 2. Audit logs on the clusters

On every cluster, as the bundle's `es-setup` guide says:

1. Turn the audit log on (`xpack.security.audit.enabled`, a rolling restart) with the recommended event filters.
2. Ship the audit log into a data stream of the same environment, with Filebeat's Elasticsearch module (or Elastic Agent).
3. Give `esm-monitor` the role `esm_audit_reader` on the cluster that holds the stream.

## 3. Connect the stream

**Admin → Audit logs** → **Connect an audit stream**:

- **The cluster that holds the audit data stream**, and the **Data stream or index pattern** (usually `logs-elasticsearch.audit-*`).
- **Format**: **Find out from the documents**, or choose **Audit log lines as Elasticsearch writes them** or **Filebeat module or Elastic Agent (ECS)**.
- **Read the history of**: **Only from now on**, or the last day, 7 or 30 days.
- **Test**, then **Connect**.

Each stream then shows its status (**up to date**, **catching up**, **cannot read**...) and which clusters' events it holds.
