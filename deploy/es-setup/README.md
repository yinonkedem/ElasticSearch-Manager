# Preparing your Elasticsearch clusters for ES Manager

ES Manager reads from your clusters with a **read-only** account. It never changes anything unless
you later enable one-click provisioning (milestone M5) with a separate account.

## 1. Create the read-only role and user (once per cluster)

Run this in **Kibana → Dev Tools** on each cluster, or use the `curl` version below. Pick a strong,
unique password per cluster, and store it only in ES Manager.

```
PUT _security/role/esm_monitor
{
  "cluster": ["monitor", "monitor_snapshot", "read_ilm", "read_slm", "read_pipeline", "read_security"],
  "indices": [
    { "names": ["*"], "privileges": ["monitor", "view_index_metadata"], "allow_restricted_indices": false }
  ],
  "metadata": { "managed_by": "esm" }
}

PUT _security/user/esm-monitor
{
  "password": "<a strong password>",
  "roles": ["esm_monitor"],
  "full_name": "ES Manager (read-only)"
}
```

The same with `curl` from a Linux server that can reach the cluster:

```bash
curl --cacert /path/to/ca.crt -u elastic -X PUT "https://es-node-01:9200/_security/role/esm_monitor" \
  -H 'Content-Type: application/json' -d @esm_monitor-role.json
curl --cacert /path/to/ca.crt -u elastic -X PUT "https://es-node-01:9200/_security/user/esm-monitor" \
  -H 'Content-Type: application/json' \
  -d '{"password":"<a strong password>","roles":["esm_monitor"],"full_name":"ES Manager (read-only)"}'
```

Prefer an API key? Create it **as the `esm-monitor` user**: `POST _security/api_key`
`{"name": "es-manager"}`. Then paste the `encoded` value from the answer into ES Manager.

## 2. What each privilege is for

These were measured on Elasticsearch 8.19 and 9.5. Remove one and only that feature stops working.
The **Test connection** button in ES Manager shows exactly which features your account allows.

| Feature in ES Manager | Privileges |
|---|---|
| Cluster health, nodes, disk, index templates | cluster `monitor` |
| Indices, mappings, settings, aliases, data streams | indices `*`: `monitor`, `view_index_metadata` |
| Lifecycle policies (ILM) | cluster `read_ilm` |
| Snapshot repositories and SLM policies | cluster `monitor_snapshot`, `read_slm` |
| Ingest pipelines | cluster `read_pipeline` |
| Users, roles, role mappings, API keys | cluster `read_security` |

None of these can change data, mappings or settings. ES Manager never reads document contents.

## 3. Network and TLS

- The ES Manager worker connects to each cluster's HTTP port (usually 9200) on the nodes you list.
  List two or more nodes per cluster; ES Manager fails over between them.
- Upload the cluster's CA certificate (PEM) when you register the cluster, or install your
  organization's CA bundle in the portal (Helm value `caBundle`).
- If **Test connection** reports "missing Authority Key Identifier" or a similar strict-check
  problem, your internal CA is an older style. Choose TLS mode **relaxed**: the certificate chain
  and host name are still verified.
