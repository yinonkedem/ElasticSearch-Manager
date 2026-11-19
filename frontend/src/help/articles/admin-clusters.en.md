---
title: Clusters
summary: Register a cluster, test what its account may do, TLS and the CA, pause, edit and remove.
audience: admin
order: 220
---
**Admin → Clusters** lists every cluster of this portal: its nodes, status, version, the account ES Manager uses, and when it was last collected.

## Add a cluster

1. **Add cluster**.
2. **Name** (for example "Prod A (payments)"), **Environment**, and **Short name** (lowercase letters, digits and dashes; it cannot be changed later).
3. **Node URLs**: two or more nodes, so ES Manager uses the next one when one is down. Press Enter after each.
4. **Authentication**: **User and password** (`esm-monitor`), or **API key** (the "encoded" value), or **None (security disabled)**.
5. **CA certificate (PEM)**: paste it or **Load from file**, when the cluster's certificate is signed by an internal CA.
6. **Certificate checking**: **Strict (recommended)**; **Relaxed** for older internal CAs (the chain and host name are still checked); **Off** for tests only.
7. **Kibana URL (optional, for links)**.
8. **Test connection**: ES Manager connects, says which node answered, the version and license, and lists **Features this account allows**: allowed, optional and not granted, or not allowed (with the privilege it needs).
9. **Add cluster**. The first collection starts within a minute.

> [!IMPORTANT]
> ES Manager reads with this account only. It never changes a cluster with it: changes are made with an account typed for each apply (requests and automations).

## Change, pause, remove

- **Edit**: change anything except the short name. Leave the password empty to keep the stored one.
- **Collect this cluster** off pauses the collection (the cluster stays listed).
- **Remove** deletes everything collected about the cluster. The cluster itself is not touched.

## Sample documents

When the sample viewer is on for this portal (Helm `config.sampleViewer: true`), a cluster can have a second account that may read documents. Only admins see samples; every view is audited, and documents are never stored.
