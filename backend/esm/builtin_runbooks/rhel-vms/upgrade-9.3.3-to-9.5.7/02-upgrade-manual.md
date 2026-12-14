---
topic: Upgrade
platform: vms
kind: runbook
order: 4
---

# Runbook: upgrade Elasticsearch, Kibana and Logstash from 9.3.3 to 9.5.7 on RHEL 9 VMs, by hand (air-gapped)

Written 2026-12-14. Every action in order, with every command, and no scripts. The same upgrade with scripts that do and check each step: [01-upgrade-with-scripts.md](01-upgrade-with-scripts.md). Based on Elastic's [rolling upgrade guide](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/elasticsearch).

## The order (read once)

| # | Step | Where | Users notice |
| --- | --- | --- | --- |
| 0 | Packages into the air gap, checksums | Windows, then every server | Nothing |
| 1 | Checks before the upgrade | Any node | Nothing |
| 2 | Snapshot | Any node | Nothing |
| 3 | Machine learning upgrade mode on (only with anomaly jobs or datafeeds) | Any node | ML jobs pause |
| 4 | **Elasticsearch, one node at a time**, in Elastic's order | Each node | Nothing (the cluster is yellow between nodes) |
| 5 | Close the Elasticsearch upgrade | Any node | ML jobs run again |
| 6 | Cluster state encryption password | Every node, then once | Nothing |
| 7 | **Kibana**: stop every Kibana, then upgrade them | Each Kibana server | **Kibana is down** |
| 8 | **Logstash**, one server at a time | Each Logstash server | A few minutes per server; Beats wait and retry |
| 9 | Final checks | Everywhere | — |

**The node order** (Elastic): data nodes first, by tier: frozen, cold, warm, hot, then other data nodes. Then nodes that are neither data nor master-eligible (ml, ingest, coordinating, transform). Then master-eligible nodes. A node with several roles goes in the **first** group that applies. Within a group the order is free, except the **elected master, which goes last**. When every node has every role (as with `elk-airgap`), all nodes are in the first group: upgrade the others in any order, the elected master last.

**There is no way down.** Once a node runs 9.5.7 it cannot go back to 9.3.3: the snapshot of step 2 is the way back. Never run more than 2 versions in the cluster, and never start a node before the previous one has finished (step 4.10).

**Conventions.** Type every command as `root` (`sudo -i`). The examples use these servers; put yours:

| Server | Runs | IP |
| --- | --- | --- |
| es-node1, es-node2, es-node3 | Elasticsearch (all roles) | 10.0.0.11, 10.0.0.12, 10.0.0.13 |
| kibana1 | Kibana | 10.0.0.21 |
| logstash1 | Logstash | 10.0.0.31 |

What 9.4 and 9.5 change, and what to do about it, is the table "What changes between 9.3.3 and 9.5.7" in [01-upgrade-with-scripts.md](01-upgrade-with-scripts.md#what-changes-between-933-and-957). Step 1.8 checks each item.

## The `es` command for every SSH tab

Paste this block in each tab where you call Elasticsearch, after `sudo -i`. It asks for the `elastic` password once (it does not show) and makes a short command, `es`, that calls the cluster. The password never appears on a command line, so it never shows in `ps`.

```bash
# a node that stays UP while you work: never the node you upgrade
export ES_URL=https://10.0.0.11:9200
# the CA of port 9200 (on Kibana: the one in kibana.yml)
export ES_CA=/etc/elasticsearch/certs/http_ca.crt
export TARGET_VERSION=9.5.7
# paste the elastic password, Enter (it does not show)
read -rs ELASTIC_PASSWORD; export ELASTIC_PASSWORD
es() { curl -sS --cacert "$ES_CA" -K <(printf 'user = "elastic:%s"\n' "$ELASTIC_PASSWORD") \
  -H 'Content-Type: application/json' -X "$1" "$ES_URL$2" "${@:3}"; echo; }
es GET /                                              # test: shows the cluster name and version
```

Use it as `es METHOD PATH [-d 'JSON']`, for example `es GET '/_cat/nodes?v'`. Put a path with `?` or `&` in single quotes. To call one particular node: `ES_URL=https://10.0.0.12:9200 es GET /`.

## Step 0 — Packages

### 0.1 Internet side (Windows PowerShell)

```powershell
$v   = "9.5.7"
$dir = "C:\elastic-transfer\elk-rpm-$v"
New-Item -ItemType Directory -Force $dir | Out-Null
Set-Location $dir
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$ProgressPreference = 'SilentlyContinue'
$base = "https://artifacts.elastic.co/downloads"
foreach ($p in "elasticsearch", "kibana", "logstash") {
  Invoke-WebRequest "$base/$p/$p-$v-x86_64.rpm"        -OutFile "$p-$v-x86_64.rpm"
  Invoke-WebRequest "$base/$p/$p-$v-x86_64.rpm.sha512" -OutFile "$p-$v-x86_64.rpm.sha512"
}
Get-ChildItem *.rpm | ForEach-Object {
  $want = (Get-Content "$($_.Name).sha512" -Raw).Split(' ')[0].Trim().ToLower()
  $got  = (Get-FileHash -Algorithm SHA512 $_.FullName).Hash.ToLower()
  "{0}: {1}" -f $_.Name, $(if ($got -eq $want) { "OK" } else { "MISMATCH - download again" })
}
```

3 lines ending in `OK`. Plugins, only if step 1.5 finds any: an Elasticsearch plugin's 9.5.7 build is at `https://artifacts.elastic.co/downloads/elasticsearch-plugins/<name>/<name>-9.5.7.zip`; a Logstash plugin that 9.5.7 does not ship needs an offline pack ([01-upgrade-with-scripts.md, Appendix C](01-upgrade-with-scripts.md#appendix-c--a-logstash-offline-plugin-pack)).

### 0.2 Each server — upload and check

In MobaXterm, drag each server's package and its `.sha512` into its home folder: `elasticsearch-9.5.7-x86_64.rpm` to every Elasticsearch node, `kibana-9.5.7-x86_64.rpm` to every Kibana server, `logstash-9.5.7-x86_64.rpm` to every Logstash server. Then on each:

```bash
cd ~ && sha512sum -c *-9.5.7-x86_64.rpm.sha512          # must print: ... OK
df -h /usr/share /var/log                  # about 2 GB free in /usr/share
```

## Step 1 — Checks before the upgrade

On es-node1, with the `es` command. Each check says what is good.

**1.1 Health and versions**

```bash
es GET '/_cluster/health?filter_path=status,number_of_nodes,unassigned_shards,initializing_shards,relocating_shards'
es GET '/_cat/nodes?v&h=name,ip,version,node.role,master,disk.used_percent,heap.percent&s=name'
```

Good: `"status":"green"`, every node on `9.3.3`, the right number of nodes.

**1.2 Write down your order.** From the `node.role` column (`c` cold, `d` data, `f` frozen, `h` hot, `s` content, `w` warm, `m` master-eligible, `v` voting-only, `l` ml, `i` ingest, `t` transform, `r` remote client) and the `*` in `master` (the elected master), fill in the order with the rules of "The order" above. Elastic's call that lists the nodes of one role, for example the frozen data nodes:

```bash
es GET '/_nodes/data_frozen:true/_none?filter_path=nodes.*.name'
```

| Order | Node | Roles | Done |
| --- | --- | --- | --- |
| 1 | es-node2 | cdfhilmrstw | ☐ |
| 2 | es-node3 | cdfhilmrstw | ☐ |
| 3 (elected master, last) | es-node1 | cdfhilmrstw | ☐ |

**1.3 Shard allocation is on, no transient or archived settings**

```bash
es GET '/_cluster/settings?flat_settings=true'
es GET '/*/_settings?flat_settings=true&filter_path=**.settings.archived*'
```

Good: no `cluster.routing.allocation.enable` (or `"all"`), an empty `"transient":{}`, and `{}` for the second call. Archived settings are removed in step 5.4.

**1.4 Disk:** every node below 85% (the low watermark; above it, replicas don't come back to that node):

```bash
es GET '/_cat/allocation?v&h=node,disk.percent,disk.avail,shards'
```

**1.5 Plugins**, on every server:

```bash
/usr/share/elasticsearch/bin/elasticsearch-plugin list      # Elasticsearch nodes; empty = none
ls /usr/share/kibana/plugins                                # Kibana; empty = none
```

Every plugin needs its 9.5.7 build (0.1).

**1.6 Settings the upgrade touches**, on every Elasticsearch node:

```bash
rpm -V elasticsearch | grep -E 'jvm.options|log4j2'               # empty = you did not edit them
grep -nE '^\s*(cluster.initial_master_nodes|discovery.seed)' /etc/elasticsearch/elasticsearch.yml
grep -nE 'RESTART_ON_UPGRADE|ES_JAVA_HOME' /etc/sysconfig/elasticsearch
```

Good: no `jvm.options` line (edits belong in `/etc/elasticsearch/jvm.options.d/`; RPM keeps an edited `jvm.options` and writes `jvm.options.rpmnew`); `discovery.seed_hosts` is set and `cluster.initial_master_nodes` is not (comment it out if it is); `RESTART_ON_UPGRADE` and `ES_JAVA_HOME` are commented out.

**1.7 Machine learning**

```bash
es GET '/_ml/anomaly_detectors?allow_no_match=true&filter_path=count'
es GET '/_ml/datafeeds?allow_no_match=true&filter_path=count'
es GET '/_ml/trained_models/_stats?filter_path=trained_model_stats.model_id,trained_model_stats.deployment_stats.state'
```

If either of the first two counts is above 0, you do step 3. Model deployments (E5, for example) move by themselves while a node restarts.

**1.8 What 9.4 and 9.5 change, in your cluster**

```bash
# {} = no downsample action: nothing to do
es GET '/_ilm/policy?filter_path=*.policy.phases.*.actions.downsample'
# "time_series" = read the TSDB line of the table
es GET '/_data_stream?filter_path=data_streams.name,data_streams.index_mode'
# {} = no remote clusters
es GET '/_remote/info'
# items for version 10, not for this upgrade
es GET '/_migration/deprecations?pretty'
```

On the Kibana servers and the Logstash servers:

```bash
# Kibana
grep -nE 'proxyUrl|i18n' /etc/kibana/kibana.yml
# Logstash (the second one: empty = the bundled Java)
grep -rnE 'partitioner|\bpipe\s*\{|elastic_integration' /etc/logstash/conf.d/
grep -nE 'JAVA_HOME' /etc/sysconfig/logstash /etc/logstash/startup.options
```

Good: no `partitioner => "default"` or `"uniform_sticky"`, no `pipe {` output (or an offline pack), no own Java older than 21.

**1.9 Kibana's migration space:** the free disk of every node is more than twice the size of these indices:

```bash
es GET '/_cat/indices/.kibana*?v&h=index,store.size&expand_wildcards=all'
```

## Step 2 — Snapshot

**2.1 The repository.** Check it exists and every node can write to it:

```bash
es GET '/_snapshot/_all?filter_path=*.type,*.settings.location'
es POST /_snapshot/backup/_verify
```

No repository yet? It needs one shared folder (NFS) mounted at the same path on every node, owned by `elasticsearch`, listed in `path.repo` in every `elasticsearch.yml` (`path.repo: ["/mnt/es-backup"]`), and a restart of each node, one at a time, waiting for green in between. Do that days before. Then register it once:

```bash
es PUT /_snapshot/backup -d '{"type":"fs","settings":{"location":"/mnt/es-backup"}}'
```

**2.2 Take the snapshot** right before step 3, with every index, the cluster state and every feature state (Kibana's saved objects, users, roles):

```bash
SNAP=pre-upgrade-9.5.7-$(date +%Y%m%d-%H%M); echo $SNAP          # write the name down
es PUT "/_snapshot/backup/$SNAP" -d '{"include_global_state":true}'
es GET "/_snapshot/backup/$SNAP?filter_path=snapshots.state,snapshots.shards,snapshots.feature_states.feature_name"
```

Repeat the last command until `"state":"SUCCESS"` (`IN_PROGRESS` = still running). `PARTIAL` or `FAILED`: fix the cause and take it again; don't start without it.

## Step 3 — Machine learning upgrade mode (only if 1.7 found jobs or datafeeds)

```bash
es POST '/_ml/set_upgrade_mode?enabled=true&timeout=10m'      # good: {"acknowledged":true}
```

It pauses the anomaly jobs and datafeeds until step 5.3.

## Step 4 — Elasticsearch, one node at a time

Do 4.1 to 4.10 on the **first** node of your order (1.2), then all of them again on the next node, until the last one (the elected master).

Work in the tab of the node you upgrade. Its `ES_URL` must point to **another** node, which stays up: for example on es-node1 `export ES_URL=https://10.0.0.12:9200`.

**4.1 Ready?**

```bash
es GET '/_cluster/health?filter_path=status,initializing_shards,relocating_shards'
es GET '/_cat/nodes?v&h=name,version,master&s=name'
```

Go on only with `green`, or, after the first node, `yellow` with `"initializing_shards":0,"relocating_shards":0`. Never more than 2 versions in the list.

**4.2 Pause replica allocation** (data nodes; a dedicated master or ml node skips 4.2 and 4.9):

```bash
es PUT /_cluster/settings -d '{"persistent":{"cluster.routing.allocation.enable":"primaries"}}'
```

**4.3 Flush** (faster recovery afterwards; `"failed":0` is good, a failure here is not critical):

```bash
es POST '/_flush?filter_path=_shards'
```

**4.4 Stop the node**

```bash
systemctl stop elasticsearch
systemctl is-active elasticsearch                           # inactive
```

**4.5 Install the new package.** Your `elasticsearch.yml`, `jvm.options.d`, the keystore and the certificates stay as they are.

```bash
rpm -Uvh ~/elasticsearch-9.5.7-x86_64.rpm
rpm -q elasticsearch                                        # elasticsearch-9.5.7-1.x86_64
systemctl daemon-reload
# new default files next to the ones you edited: compare them later
find /etc/elasticsearch -name '*.rpmnew'
```

A signature warning (`NOKEY`, or the key is refused) is normal on RHEL 9: the SHA-512 check of 0.2 protects the package.

**4.6 Plugins** (only if 1.5 listed any), for each plugin:

```bash
P=analysis-icu                                     # the plugin's name, from 1.5
/usr/share/elasticsearch/bin/elasticsearch-plugin remove "$P"
/usr/share/elasticsearch/bin/elasticsearch-plugin install --batch "file:///root/$P-9.5.7.zip"
```

**4.7 Start the node.** `systemctl` waits until the node is ready (up to 15 minutes):

```bash
systemctl start elasticsearch
systemctl is-active elasticsearch                           # active
```

If it fails: `journalctl -u elasticsearch -n 50` and `tail -n 100 /var/log/elasticsearch/<cluster name>.log`. The first `ERROR` names the setting. Fix it, start again.

**4.8 The node is back** with 9.5.7 (repeat until it is in the list):

```bash
es GET '/_cat/nodes?v&h=name,version,master&s=name'
```

**4.9 Allocation back on**

```bash
es PUT /_cluster/settings -d '{"persistent":{"cluster.routing.allocation.enable":null}}'
```

**4.10 Wait for the shards.** This loop shows the health every 10 seconds; stop it with **Ctrl+C**:

```bash
while :; do
  es GET '/_cluster/health?filter_path=status,initializing_shards,relocating_shards,unassigned_shards'
  sleep 10
done
```

The node is done when the status is **green**, or **yellow with `initializing_shards` and `relocating_shards` both 0**. Yellow is normal until the last node: a replica cannot be placed on a node that runs an older version than its primary. What is being copied:

```bash
es GET '/_cat/recovery?v&active_only=true&h=index,shard,stage,source_node,target_node,bytes_percent'
```

Tick the node in your table, then 4.1 on the next one.

## Step 5 — Close the Elasticsearch upgrade

After the last node, on any node:

**5.1 Every node on 9.5.7**

```bash
es GET '/_cat/nodes?v&h=name,version,master&s=name'
```

**5.2 Allocation on, and green** (the loop of 4.10 until `green`):

```bash
es GET '/_cluster/settings?flat_settings=true&filter_path=**.allocation.enable'      # {} = on
es GET '/_cluster/health?filter_path=status'
```

If the first answer still shows `primaries`, run the command of 4.9. Not green after a while: `es GET /_cluster/allocation/explain?pretty` says why.

**5.3 Machine learning upgrade mode off** (only if you did step 3):

```bash
es POST '/_ml/set_upgrade_mode?enabled=false&timeout=10m'
es GET '/_ml/info?filter_path=upgrade_mode'                                            # false
```

**5.4 Archived settings** (settings 9.5 no longer knows; only if 1.3 or this call finds any):

```bash
es GET '/_cluster/settings?flat_settings=true&filter_path=**.archived*'
es PUT /_cluster/settings -d '{"persistent":{"archived.*":null}}'
# for each index that 1.3 listed (put its name in I)
I=my-old-index
es PUT "/$I/_settings" -d '{"archived.*":null}'
```

**5.5 The health report**

```bash
es GET '/_health_report?verbose=false&filter_path=status,indicators.*.status,indicators.*.symptom'
```

## Step 6 — Cluster state encryption password

A cluster created before 9.5 has no password for cluster state encryption after the upgrade. It stays healthy, but features that keep secrets in the cluster state cannot store them (HTTP 503) until each node has one. Elastic's order: **both settings on every node first, then one reload for all nodes at once.** No restart. Do it only now: a 9.3.3 node does not start with a keystore setting it does not know.

**6.1 Every Elasticsearch node.** This puts a random password and its id `v1` in the node's keystore. The password is per node and stays only there: you don't need to write it down.

```bash
KS=/usr/share/elasticsearch/bin/elasticsearch-keystore
openssl rand -base64 32 | tr -d '\n' | $KS add -x cluster.state.encryption.password.v1
printf v1 | $KS add -x -f cluster.state.encryption.active_password_id
chown root:elasticsearch /etc/elasticsearch/elasticsearch.keystore
chmod 660 /etc/elasticsearch/elasticsearch.keystore
$KS list | grep cluster.state                      # the two settings
```

(If the keystore has a password, `$KS add cluster.state.encryption.password.v1` asks for it, then for the value: type a long random password. Then `$KS add -f cluster.state.encryption.active_password_id` and type `v1`.)

**6.2 Once, on any node**, after 6.1 on **every** node:

```bash
es POST '/_nodes/reload_secure_settings?filter_path=nodes.*.name,nodes.*.reload_exception'
```

Good: each node's name and no `reload_exception`. (A keystore with a password: add `-d '{"secure_settings_password":"<keystore password>"}'`.)

**6.3 Check each node** (send it to each one):

```bash
for n in 10.0.0.11 10.0.0.12 10.0.0.13; do
  echo "== $n"
  ES_URL=https://$n:9200 es GET '/_health_report/cluster_state_encryption?pretty' | grep -E '"status"|password_id'
done
```

Good: `"status" : "green"` with `"active_password_id" : "v1"` and `"metadata_password_id" : "v1"` on each node.

**A node added to this cluster later** gets 6.1 before its first start.

## Step 7 — Kibana

Kibana has **no rolling upgrade**: an old and a new Kibana running together can lose saved objects. Every Kibana stops first. Kibana is down until 7.5.

**7.1 Every Kibana server — stop**

```bash
systemctl stop kibana
systemctl is-active kibana                                   # inactive
ss -Hltn 'sport = :5601'                                     # empty: nothing listens any more
```

**7.2 kibana1 — install.** Your `kibana.yml`, the Kibana keystore and the certificates stay.

```bash
rpm -Uvh ~/kibana-9.5.7-x86_64.rpm
rpm -q kibana                                                # kibana-9.5.7-1.x86_64
systemctl daemon-reload
find /etc/kibana -name '*.rpmnew'
```

Plugins (only if 1.5 listed any): `/usr/share/kibana/bin/kibana-plugin remove <name>`, then `/usr/share/kibana/bin/kibana-plugin install file:///root/<plugin>-9.5.7.zip`.

**7.3 Keep Kibana in English** (9.5 follows the browser's language). Skip it if you want that.

```bash
cp -p /etc/kibana/kibana.yml /etc/kibana/kibana.yml.bak-$(date +%Y%m%d)
printf 'i18n.detectBrowserLocale: false\ni18n.allowLocaleCookie: false\n' >> /etc/kibana/kibana.yml
```

**7.4 Start, and wait until it is available.** The first start migrates the saved objects: a few minutes.

```bash
systemctl start kibana
tail -f /var/log/kibana/kibana.log            # wait for "Kibana is now available", then Ctrl+C
```

Check the version and state (it asks for the `elastic` password; use `https` if `server.ssl.enabled: true`, and the address of `server.host` if it is not `0.0.0.0`):

```bash
curl -s -u elastic http://127.0.0.1:5601/api/status |
  python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["version"]["number"], d["status"]["overall"]["level"])'
```

Good: `9.5.7 available`.

**7.5 The other Kibana servers:** 7.2 to 7.4 on each (they may go together, now that the first one has migrated). Then in the browser: log in, and reload with **Ctrl+F5** if a page looks wrong.

## Step 8 — Logstash

On each Logstash server, **one at a time**.

**8.1 Stop.** Logstash finishes the events in flight first; with a persistent queue the waiting events stay on disk. Beats senders wait and retry.

```bash
systemctl stop logstash
systemctl is-active logstash                                 # inactive
```

**8.2 Install.** `logstash.yml`, `pipelines.yml`, `conf.d`, `jvm.options` and the Logstash keystore stay.

```bash
rpm -Uvh ~/logstash-9.5.7-x86_64.rpm
rpm -q logstash                                              # logstash-9.5.7-1.x86_64
systemctl daemon-reload
find /etc/logstash -name '*.rpmnew'
```

Offline plugin pack (only if you need one): `/usr/share/logstash/bin/logstash-plugin install file:///root/logstash-offline-plugins-9.5.7.zip`.

**8.3 Test the configuration** as user `logstash`, about a minute. For each `path.config` in `/etc/logstash/pipelines.yml` (here the default, `conf.d`):

```bash
install -d -o logstash -g logstash /var/lib/logstash/configtest
# the keystore password, if any, comes from /etc/sysconfig/logstash
( set -a; [ -r /etc/sysconfig/logstash ] && . /etc/sysconfig/logstash; set +a
  runuser -u logstash -- /usr/share/logstash/bin/logstash --path.settings /etc/logstash \
    --path.data /var/lib/logstash/configtest \
    --path.config '/etc/logstash/conf.d/*.conf' --config.test_and_exit )
rm -rf /var/lib/logstash/configtest
```

Good: `Configuration OK`. Otherwise the error names the file and the line: fix it before 8.4.

**8.4 Start and check**

```bash
systemctl start logstash
# 9.5.7 and green (after a minute)
curl -s 'http://127.0.0.1:9600/?pretty' | grep -E '"version"|"status"'
curl -s 'http://127.0.0.1:9600/_node/stats/pipelines?filter_path=pipelines.*.events&pretty'
```

Run the last command twice a minute apart: the `in` and `out` numbers grow while events come in. (`api.http.host` in `logstash.yml` decides the address of port 9600.)

## Step 9 — Final checks

On any node:

```bash
es GET '/_cat/nodes?v&h=name,version,master&s=name'          # every node 9.5.7
es GET '/_cluster/health?filter_path=status'                 # green
es GET '/_ml/info?filter_path=upgrade_mode'                  # false
es GET '/_ml/trained_models/_stats?filter_path=trained_model_stats.model_id,trained_model_stats.deployment_stats.state'
es GET '/_health_report?verbose=false&filter_path=status,indicators.*.status'
# twice, a minute apart: the counts grow
es GET '/_cat/indices/logs-*?v&h=index,docs.count&s=index'
```

On every server: `systemctl is-active elasticsearch` (or `kibana`, `logstash`) says `active`, and `systemctl is-enabled ...` says `enabled`.

If you use E5 semantic search: `es POST /_inference/text_embedding/e5 -d '{"input":"test"}'` answers with a vector.

Then: the `.rpmnew` files from 4.5, 7.2 and 8.2, compared with yours when you have time; Beats and Elastic Agent senders later, at your own pace (9.3 senders work with a 9.5.7 cluster). Keep the 9.3.3 RPMs and the snapshot until you are sure.

## When something goes wrong

| What you see | Why | What to do |
| --- | --- | --- |
| `curl: (60) SSL certificate problem` | `ES_CA` is not the CA of port 9200, or `ES_URL` uses a name the certificate does not have | Use the CA file and the address (IP) the certificate names |
| `"status":401` | Wrong password in `ELASTIC_PASSWORD` | `read -rs ELASTIC_PASSWORD; export ELASTIC_PASSWORD` again |
| `es` hangs or `Connection refused` | `ES_URL` points to the node you stopped | `export ES_URL=` another node |
| The node does not start after `rpm -U` | Usually a setting | The first `ERROR` in the log names it; compare with the `.rpmnew` file; `systemctl start elasticsearch` again |
| The node starts but is not in `_cat/nodes` | It cannot reach the others on 9300, or `cluster.initial_master_nodes` is set | The log; comment out `cluster.initial_master_nodes`; check the firewall |
| Yellow for a long time after 4.9 | Big shards are being copied | 4.10's recovery call; wait |
| Yellow with 0 initializing after the last node | A replica cannot be placed | `es GET '/_cluster/allocation/explain?pretty'` (often a disk above 85%) |
| Kibana: `Kibana server is not ready yet` for long | The migration still runs, or failed | `tail -f /var/log/kibana/kibana.log`. Never start an old Kibana now |
| Kibana: `This version of Kibana requires Elasticsearch v9.5.7 on all nodes` | A node still runs 9.3.3 | Finish step 4 |
| Logstash: kafka `partitioner` error | Removed in 9.5 | Remove the `partitioner` line |
| Logstash: `Couldn't find any output plugin named 'pipe'` | The plugin left the package in 9.5 | Offline pack, 8.2 |
| HTTP 503 when saving a connector or data source secret | No cluster state encryption password | Step 6 |

**The way back.** Elasticsearch cannot be downgraded. Before the first node, stopping costs nothing. After it, the usual answer is to fix the cause and finish. A real way back means a new 9.3.3 cluster with empty data folders and a restore of the step 2 snapshot (`es POST /_snapshot/backup/<name>/_restore -d '{"include_global_state":true}'`); what was indexed after the snapshot is lost. Kibana's saved objects alone: restore only the `kibana` feature state, with every Kibana stopped.

## Sources

- [Elastic: Upgrade Elasticsearch (rolling upgrade)](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/elasticsearch)
- [Elastic: Prepare to upgrade](https://www.elastic.co/docs/deploy-manage/upgrade/prepare-to-upgrade) and [upgrade paths](https://www.elastic.co/docs/deploy-manage/upgrade)
- [Elastic: Upgrade Kibana](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/kibana)
- [Elastic: Upgrading Logstash using package managers](https://www.elastic.co/docs/reference/logstash/upgrading-using-package-managers)
- [Elastic: Cluster state encryption (9.5+)](https://www.elastic.co/docs/reference/elasticsearch/cluster-state-encryption-key)
- [Elastic: Elasticsearch breaking changes](https://www.elastic.co/docs/release-notes/elasticsearch/breaking-changes) and [known issues](https://www.elastic.co/docs/release-notes/elasticsearch/known-issues)
- [Elastic: Kibana breaking changes](https://www.elastic.co/docs/release-notes/kibana/breaking-changes) and [Logstash breaking changes](https://www.elastic.co/docs/release-notes/logstash/breaking-changes)
