# Preparing your Elasticsearch clusters for ES Manager

ES Manager reads from your clusters with a **read-only** account. It changes a cluster only when an admin
applies an approved request or an automation, with an admin account typed for that apply and never stored
(section 5), or runs the script the portal gives.

A cluster **without security** (often Elasticsearch 7.x with a basic license, `xpack.security.enabled: false`)
needs no account: register it with authentication **None (security disabled)** and `http://` node URLs. Anyone on
its network can then read and change it, so consider turning security on: the basic license has it since 6.8 and
7.1.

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
| Field usage (which fields searches use) | indices `*`: `monitor` (included above) |
| Components: who connects (Logstash, Beats, Kibana), index names, LLM inference endpoints, ML models | cluster `monitor`, indices `*`: `view_index_metadata` (included above) |
| Components: which servers send data with which Beat, and their OS (optional) | `esm_components_reader`: [section 8](#8-optional-which-servers-send-beats-data) |
| Exact document counts of indices with nested fields (optional) | indices `*`: `read`, **not** granted on purpose: without it the counts include nested documents |

None of these can change data, mappings or settings. ES Manager never reads document contents.

## 3. Optional: disk usage per field

The data catalog can show how much disk each field of an index takes (**Disk usage** tab of an index
pattern). Elasticsearch reads the whole index to measure this, so an admin starts it by hand, one index at a
time. It needs one more privilege, in its own role:

```
PUT _security/role/esm_disk_usage
{
  "indices": [
    { "names": ["*"], "privileges": ["indices:admin/analyze_disk_usage"], "allow_restricted_indices": false }
  ],
  "metadata": { "managed_by": "esm" }
}

PUT _security/user/esm-monitor
{ "roles": ["esm_monitor", "esm_disk_usage"], "full_name": "ES Manager (read-only)" }
```

(Updating an existing user without `password` keeps its password.)

The role grants only this analysis (measured on 8.19 and 9.5): the account still cannot read documents or
change or delete anything. ES Manager notices the new privilege within ten minutes; **Test connection**
shows it at once. Without it, everything else works and the tab explains how to enable it.

## 4. Optional: sample documents

When the portal's sample document viewer is on (Helm value `config.sampleViewer: true`, off by default), admins
can look at a few documents of an index. Reading documents needs an account that may read them: never the
`esm-monitor` account. Either each admin enters an account when looking (for example their own, so the
Elasticsearch audit log shows who read), or you save one per cluster in the portal (encrypted). For a saved
account, create a dedicated user:

```
PUT _security/role/esm_sample_reader
{
  "indices": [ { "names": ["*"], "privileges": ["read"], "allow_restricted_indices": false } ],
  "metadata": { "managed_by": "esm" }
}

PUT _security/user/esm-sample
{ "password": "<a strong password>", "roles": ["esm_sample_reader"], "full_name": "ES Manager (sample documents)" }
```

Narrow `names` to the index patterns admins may look at, and hide fields the portal must never show with
field-level security, for example `"field_security": { "grant": ["*"], "except": ["customer.email", "card.*"] }`.
The portal also hides values of fields named like passwords, tokens or card numbers (add names with the Helm
value `config.sampleRedact`).

## 5. Setting up approved requests, and automations

ES Manager never changes a cluster with its own `esm-monitor` account: that account only reads, for the dry run
and for checking what was set up. To apply a plan or run an automation, an admin enters an account for that
apply; the server does not keep it (the admin may keep it in their browser tab for 30 minutes). Automations
need what their steps do: their roles and role mappings need `manage_security`, an S3 repository needs
`manage` (cluster), a lifecycle policy `manage_ilm`. A plan's account needs:

| For | Privileges |
|---|---|
| Lifecycle policies | cluster `manage_ilm` |
| Ingest pipelines (only when a team's time field is not `@timestamp`) | cluster `manage_pipeline` |
| Component and index templates | cluster `manage_index_templates` |
| Roles and role mappings | cluster `manage_security` |
| API keys | cluster `manage_own_api_key` (or `manage_api_key`), and every privilege the keys grant |
| Data streams and indices | index `create_index` (data streams), `manage` (an index with its alias) on the new names |

`manage_security` can grant anything, so in practice this is a DBA's own admin account (with basic
authentication: an API key cannot create API keys that have privileges). ES Manager checks the account with
`_has_privileges` and lists what is missing before changing anything.

When you prefer not to enter such an account in the portal, download the plan as a Kibana Dev Tools or bash
(curl) script on the request's **Setup** tab and run it yourself. The script can be run again: existing data
streams and indices are skipped, and API keys are created only when you answer yes. Within 5 minutes the portal
sees the objects (with its read-only account) and marks the request set up.

The reader role grants the data only. People who read it in Kibana also need Kibana access (Discover and so
on) from a role you already map to them.

Every object ES Manager creates carries `_meta: {managed_by: esm, project, request_id}` (roles and keys:
`metadata`), so the portal knows its owner. The dry run reports a conflict, and the apply stops, when an object
with the same name exists that ES Manager does not manage for that project.

## 6. Network and TLS

- The ES Manager worker connects to each cluster's HTTP port (usually 9200) on the nodes you list.
  List two or more nodes per cluster; ES Manager fails over between them.
- Upload the cluster's CA certificate (PEM) when you register the cluster, or install your
  organization's CA bundle in the portal (Helm value `caBundle`).
- If **Test connection** reports "missing Authority Key Identifier" or a similar strict-check
  problem, your internal CA is an older style. Choose TLS mode **relaxed**: the certificate chain
  and host name are still verified.

## 7. Audit logs: who did what

ES Manager shows who made each change, what every user and API key does, and every refused request and failed
sign-in. It reads this from the clusters' **security audit logs** (a Platinum feature). Four steps, once per
environment:

**1. Turn on audit logging** on every node (`elasticsearch.yml`, a rolling restart):

```yaml
xpack.security.audit.enabled: true
```

The defaults are right for ES Manager: every event type except `authentication_success`, no request bodies
(`xpack.security.audit.logfile.events.emit_request_body` stays `false`), and the cluster uuid on every event.
These settings are dynamic, so you can tune them later without a restart:

```
PUT _cluster/settings
{
  "persistent": {
    "xpack.security.audit.logfile.events.include": ["access_denied", "access_granted", "anonymous_access_denied",
      "authentication_failed", "connection_denied", "tampered_request", "run_as_denied", "run_as_granted",
      "security_config_change"],
    "xpack.security.audit.logfile.events.ignore_filters.esm.users": ["esm-monitor", "esm-telemetry"]
  }
}
```

`access_granted` logs every request, which is what "who reads and writes what" needs; on very busy clusters it
is a lot of log. The `ignore_filters` line leaves out ES Manager's own accounts (it ignores their routine
requests anyway); add other chatty service accounts the same way.

**2. Ship the audit log** into a data stream on one cluster of the same network, with Filebeat on every node.
[`filebeat-audit.yml`](filebeat-audit.yml) uses Filebeat's `elasticsearch` module and writes to
`logs-elasticsearch.audit-default`. The account it writes with needs:

```
PUT _security/role/filebeat_audit_writer
{
  "cluster": ["monitor", "read_pipeline", "manage_ingest_pipelines"],
  "indices": [
    { "names": ["logs-elasticsearch.audit-*"], "privileges": ["create_doc", "auto_configure"] }
  ]
}
```

(`manage_ingest_pipelines` lets Filebeat load the module's pipeline on its first start; you can instead run
`filebeat setup --pipelines --modules elasticsearch` once with an admin account and leave it out.) Elastic
Agent with the Elasticsearch integration works too, and so do the raw JSON lines shipped any other way:
ES Manager recognizes each format.

Keep the stream short: ES Manager keeps the counts and the important events in its telemetry store. The
built-in `logs` lifecycle policy that `logs-*` streams get never deletes, so give the audit stream its own
template and policy, for example 30 days (checked on 8.19 and 9.5; before 8.12 the component templates are
called `logs-mappings` and `logs-settings`):

```
PUT _ilm/policy/audit-logs
{
  "policy": {
    "phases": {
      "hot": { "actions": { "rollover": { "max_age": "1d", "max_primary_shard_size": "50gb" } } },
      "delete": { "min_age": "30d", "actions": { "delete": {} } }
    }
  }
}

PUT _index_template/logs-elasticsearch.audit
{
  "index_patterns": ["logs-elasticsearch.audit-*"],
  "data_stream": {},
  "priority": 200,
  "composed_of": ["logs@mappings", "logs@settings", "ecs@mappings"],
  "template": { "settings": { "index.lifecycle.name": "audit-logs" } }
}
```

Create both before Filebeat first writes. For a stream that already exists, `POST
logs-elasticsearch.audit-default/_rollover` once, so its next backing index follows the policy, and set
`index.lifecycle.name: audit-logs` on its older backing indices too.

**3. Let ES Manager read it.** On the cluster that holds the stream, give the `esm-monitor` user the
`esm_audit_reader` role ([`esm_audit_reader-role.json`](esm_audit_reader-role.json): `read` and
`view_index_metadata` on `logs-elasticsearch.audit-*`, nothing else):

```
PUT _security/role/esm_audit_reader
{
  "indices": [
    { "names": ["logs-elasticsearch.audit-*"], "privileges": ["read", "view_index_metadata"],
      "allow_restricted_indices": false }
  ],
  "metadata": { "managed_by": "esm" }
}

PUT _security/user/esm-monitor
{ "roles": ["esm_monitor", "esm_audit_reader"], "full_name": "ES Manager (read-only)" }
```

**4. Connect it** in ES Manager: **Admin → Audit logs → Test**, then **Connect**. The test shows whether the
account may read it, which format the events have, and which clusters' events it holds (matched by cluster
uuid). The telemetry store must be set up first (**Admin → Telemetry store**).

What ES Manager keeps, in the telemetry store (`esm-audit-activity`, `esm-audit-events`):

- requests per minute, per cluster, user or API key, kind (read, write, admin...), index pattern and outcome;
- one by one: security changes (users, roles, role mappings, API keys), admin changes (indices, templates,
  policies, pipelines, settings), refused requests and failed sign-ins, without request bodies;
- who made each change in the **Activity** timeline: matched by name (indices, users, roles, keys), else by
  the action and its time.

The telemetry account needs nothing more: its `esm_telemetry_writer` role already covers `esm-*`.

## 8. Optional: which servers send Beats data

The **Components** scan of a cluster (on its **Servers and components** tab) shows what else works with it. With
`esm-monitor` alone it sees:

- **who connects to each node**: Logstash (with its version), Beats and Kibana, by IP address, from the nodes'
  HTTP statistics. Beats 8 and 9 introduce themselves only as "beats", so this shows that a Beat connects but
  not which one;
- **which Beats and versions write** to the cluster, from index names (`filebeat-8.19.2`), and which products
  have stack monitoring (`.monitoring-logstash-*`...);
- **its LLMs and models**: inference endpoints (an OpenAI-compatible service such as an embedding proxy, with
  its URL) and the models loaded in machine learning nodes (E5, ELSER).

A Beat that sends through Logstash never connects to Elasticsearch itself. To see **which servers send data,
with which Beat and version, and their OS**, the scan counts the last hour of Beats data. That needs read on
the Beats indices, limited with field-level security (Platinum) to six fields, so the account still cannot
read a log line:

```
PUT _security/role/esm_components_reader
{
  "indices": [
    {
      "names": ["filebeat-*", "metricbeat-*", "auditbeat-*", "packetbeat-*", "heartbeat-*", "winlogbeat-*",
                "logs-*", "metrics-*"],
      "privileges": ["read"],
      "field_security": {
        "grant": ["@timestamp", "host.name", "host.os.name", "host.os.version", "agent.type", "agent.version"]
      },
      "allow_restricted_indices": false
    }
  ],
  "metadata": { "managed_by": "esm" }
}

PUT _security/user/esm-monitor
{ "roles": ["esm_monitor", "esm_components_reader"], "full_name": "ES Manager (read-only)" }
```

(Keep any other roles the user has, such as `esm_disk_usage`.) The count runs only when someone presses
**Components**, over the last hour, with a 20-second limit. Without the role, the scan says so and shows the
rest.

The portal never logs in to the servers: a Beat that is installed but sends nothing, or a Logstash that has not
connected in the last minutes, is not seen.
