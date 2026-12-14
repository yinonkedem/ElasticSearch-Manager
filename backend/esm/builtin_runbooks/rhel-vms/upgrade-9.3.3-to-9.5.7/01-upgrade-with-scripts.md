---
topic: Upgrade
platform: vms
kind: runbook
order: 3
---

# Runbook: upgrade Elasticsearch, Kibana and Logstash from 9.3.3 to 9.5.7 on RHEL 9 VMs, with scripts (air-gapped)

Written 2026-12-14. For a cluster installed from RPMs: Elasticsearch data nodes, one or more Kibana servers and Logstash, on RHEL 9 with no internet access. Based on Elastic's [rolling upgrade guide](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/elasticsearch). The same steps by hand, with every command: [02-upgrade-manual.md](02-upgrade-manual.md).

## How this works (read once)

- **The order is fixed.** Backup (snapshot) → Elasticsearch, **one node at a time** → close the Elasticsearch upgrade → Kibana (**every Kibana stopped first**) → Logstash → final checks. Elastic's rule for the nodes: data nodes first (frozen, cold, warm, hot, then other data nodes), then nodes that are neither data nor master-eligible, then master-eligible nodes, with the **elected master last**. When every node has every role, they are all data nodes and only the elected master has to wait for the end. `plan.sh` works out the order of your cluster and shows it.
- **There is no way down.** Once a node runs 9.5.7, Elasticsearch cannot go back to 9.3.3. The snapshot of Part 4 is the only way back. Do not start the upgrade without it.
- **The same folder on every server**, at `/opt/elk-upgrade`. One file in it, `scripts/env.sh`, lists your servers. Every script reads it and works out by itself what is installed on the server it runs on.
- **Each step says where to type it:** a server name, or **ALL** (every server; MobaXterm's **MultiExec** sends what you type to every open tab), or **ALL ES** (every Elasticsearch node).
- **Every script ends with** `Result: 12 passed, 1 warnings, 0 failed`. **Go on only when it says `0 failed`.** A `[FAIL]` line says what is wrong: fix it and run the same command again. Running a script twice is always safe: an upgrade script that stopped half-way finishes the job when you run it again.
- **Passwords** are asked for and never stored. To type the `elastic` password only once per tab: `read -rs ELASTIC_PASSWORD; export ELASTIC_PASSWORD`.
- **What users notice:** Elasticsearch keeps answering the whole time (the cluster is yellow between nodes; that is normal). Kibana is down from Part 7.1 until Part 7.2 ends, a few minutes plus its saved-object migration. Each Logstash server stops for a few minutes; Beats senders wait and send again, and a persistent queue keeps its events on disk.
- **Time:** about 15 to 30 minutes per Elasticsearch node, mostly waiting for the shards. Plan a half day for 3 nodes, Kibana and Logstash, and announce a Kibana window.

| Server (example name) | What it runs | Example IP |
| --- | --- | --- |
| es-node1, es-node2, es-node3 | Elasticsearch data nodes (all roles) | 10.0.0.11, 10.0.0.12, 10.0.0.13 |
| kibana1 (kibana2 ...) | Kibana | 10.0.0.21 |
| logstash1 | Logstash | 10.0.0.31 |

Your cluster may have more nodes or other roles: list them all in `env.sh`, and follow the order `plan.sh` shows.

## What changes between 9.3.3 and 9.5.7

`precheck.sh` looks for each of these in your cluster. Read the lines that apply to you.

| Product | Change | What to do |
| --- | --- | --- |
| Elasticsearch 9.5 | **Cluster state encryption.** A cluster created before 9.5 has no password for it after the upgrade. It stays healthy, but features that keep secrets in the cluster state cannot store them (HTTP 503) | Part 6.2: one password per node in its keystore, then one reload. No restart |
| Elasticsearch 9.4 | ILM `downsample` no longer force-merges by default | If you rely on it: `"force_merge_index": true` in the downsample action |
| Elasticsearch 9.4, 9.5 | Time series (TSDB) data streams: sequence numbers off (no `if_seq_no`); documents more than 9 minutes in the future are rejected (was 30) | Only if you have TSDB data streams: raise `index.look_ahead_time` in their template if needed |
| Elasticsearch 9.4.5 / 9.5.1 | An ILM `allocate` action with `number_of_replicas` now removes `auto_expand_replicas` | Nothing, unless you mix the two |
| Elasticsearch 9.5 | Cross-cluster search: an exclusion (`-index`) only affects the targets listed before it | Only with remote clusters |
| Elasticsearch 9.4+ (known issue) | A `bool` query with a `term` filter on a value that is missing can be slow | Use `terms` (`{"terms": {"type": ["error"]}}`) for such filters |
| Kibana 9.5 | Kibana appears in the browser's language (German, French, Japanese, Chinese) | `upgrade-kibana.sh` keeps it English (`KIBANA_KEEP_ENGLISH=yes` in `env.sh`) |
| Kibana 9.5 | `GET /api/status` shows the full answer only to users with `cluster:monitor` | Monitoring tools that call it without that privilege get less |
| Kibana 9.5.2 | The email connector checks an HTTPS proxy's certificate | Only with `xpack.actions.proxyUrl`: trust the proxy's CA |
| Kibana 9.4 | Role API: at most 100 index names in one privilege entry | Split bigger entries |
| Logstash 9.4 | Java 21 or later (the bundled JDK is fine) | Only if `LS_JAVA_HOME` points to your own Java |
| Logstash 9.5 | Kafka output: `partitioner => "default"` or `"uniform_sticky"` fails to start; the `pipe` plugin is no longer in the package | Remove the partitioner line; for `pipe`, an offline plugin pack (Appendix C) |

9.5.7 is also the first 9.5 release with the fix for the `simple_pattern` tokenizer, and it contains security fixes for ES|QL. If Elastic has published a later 9.5 patch by the time you upgrade, consider it: the version is one line in `env.sh`.

## Part 1 — Prepare the files (on Windows)

### 1.1 Internet side: download the packages

In PowerShell. This downloads 7 files into `C:\elastic-transfer\elk-rpm-9.5.7` and checks them:

```powershell
$v   = "9.5.7"
$dir = "C:\elastic-transfer\elk-rpm-$v"
New-Item -ItemType Directory -Force $dir | Out-Null
Set-Location $dir
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$ProgressPreference = 'SilentlyContinue'                   # makes the download much faster
$base = "https://artifacts.elastic.co/downloads"
foreach ($p in "elasticsearch", "kibana", "logstash") {
  Invoke-WebRequest "$base/$p/$p-$v-x86_64.rpm"        -OutFile "$p-$v-x86_64.rpm"
  Invoke-WebRequest "$base/$p/$p-$v-x86_64.rpm.sha512" -OutFile "$p-$v-x86_64.rpm.sha512"
}
Invoke-WebRequest "https://artifacts.elastic.co/GPG-KEY-elasticsearch" -OutFile "GPG-KEY-elasticsearch"
Get-ChildItem *.rpm | ForEach-Object {
  $want = (Get-Content "$($_.Name).sha512" -Raw).Split(' ')[0].Trim().ToLower()
  $got  = (Get-FileHash -Algorithm SHA512 $_.FullName).Hash.ToLower()
  "{0}: {1}" -f $_.Name, $(if ($got -eq $want) { "OK" } else { "MISMATCH - download again" })
}
```

You should see 3 lines that end in `OK`. `GPG-KEY-elasticsearch` is optional (Elastic's public signing key): without it the scripts still check the SHA-512 checksum.

**Only if you have plugins** (`precheck.sh` tells you; most clusters have none):

- An Elasticsearch plugin needs its 9.5.7 build: `https://artifacts.elastic.co/downloads/elasticsearch-plugins/<name>/<name>-9.5.7.zip`.
- A Kibana plugin needs its build for exactly 9.5.7, from its vendor.
- A Logstash plugin that 9.5.7 no longer ships (for example `pipe`), or one you added yourself: an offline pack, Appendix C.

### 1.2 The scripts

`upgrade-9.3.3-to-9.5.7-bundle-txt.zip`: the folder `rhel-vms/upgrade-9.3.3-to-9.5.7` from GitHub, where every file ends in `.txt` so it passes a transfer that accepts only text. Appendix B makes it.

Carry the zip and the downloaded files into the air gap.

### 1.3 Inside the air gap: fill in env.sh

Extract the zip (right-click → **Extract All**). Open `upgrade-9.3.3-to-9.5.7\scripts\env.sh.txt` in Notepad and put in your values. Keep the format: names or IPs in brackets, separated by spaces.

```bash
FROM_VERSION=9.3.3
TARGET_VERSION=9.5.7
ES_HOSTS=(10.0.0.11 10.0.0.12 10.0.0.13)     # EVERY Elasticsearch node, as its certificate names it
KIBANA_HOSTS=(10.0.0.21)                     # EVERY Kibana server
LOGSTASH_HOSTS=(10.0.0.31)
SNAPSHOT_REPO=backup                         # your snapshot repository
```

- `ES_HOSTS` must list **every** node of the cluster, by the address its HTTP certificate names (the IP for a cluster made by `elk-airgap`). The first one is where the cluster checks run.
- `SNAPSHOT_REPO`: the name of your snapshot repository. If you have none yet, see 4.1 now: it needs a shared folder and a restart of each node, so it is done **before** the upgrade day.
- `ES_CA` stays empty when the CA is in a usual place (`/etc/elasticsearch/certs/http_ca.crt` on the nodes, the CA in `kibana.yml` on Kibana, `/etc/logstash/certs/http_ca.crt` or `/opt/elk-airgap/certs/` on Logstash). Otherwise put the path of the CA that signed the certificates of port 9200.

Save. `env.sh` holds no passwords.

## Part 2 — Put the files on every server (MobaXterm)

**2.1** Open one SSH tab per server (all Elasticsearch nodes, every Kibana and Logstash server) and close other tabs: MultiExec types into every open tab.

**2.2 Upload.** In each tab, drag into the home folder (the **Sftp** panel on the left):

| Tab | Drag in |
| --- | --- |
| Each Elasticsearch node | the `upgrade-9.3.3-to-9.5.7` folder, `elasticsearch-9.5.7-x86_64.rpm` + `.sha512`, `GPG-KEY-elasticsearch` (optional), its plugin `.zip` files if any |
| Each Kibana server | the folder, `kibana-9.5.7-x86_64.rpm` + `.sha512`, `GPG-KEY-elasticsearch` (optional) |
| Each Logstash server | the folder, `logstash-9.5.7-x86_64.rpm` + `.sha512`, `GPG-KEY-elasticsearch` (optional), the offline pack if any |

**2.3 ALL** — MultiExec on:

```bash
sudo bash ~/upgrade-9.3.3-to-9.5.7/setup-bundle.sh.txt
```

It gives the files their real names back, removes Windows line endings, moves the packages to `/opt/elk-upgrade/packages`, copies everything to `/opt/elk-upgrade`, and says what it found:

```
  [OK]   elasticsearch 9.3.3 is installed; the upgrade takes it to 9.5.7
  [OK]   Its package is here: elasticsearch-9.5.7-x86_64.rpm + .sha512
  [OK]   This server is 10.0.0.12 in ES_HOSTS
```

A `[WARN]` says what is missing: upload it and run the same command again.

## Part 3 — Check before the upgrade (a day before is fine)

**ALL**, MultiExec on:

```bash
sudo -i
cd /opt/elk-upgrade/scripts
read -rs ELASTIC_PASSWORD; export ELASTIC_PASSWORD      # paste the password, Enter
./precheck.sh
```

It changes nothing. Each server checks itself: its installed version, its new package (SHA-512 and signature), free space, settings that the upgrade touches, plugins. The first node of `ES_HOSTS` also checks the cluster: health, versions, **the upgrade order**, disk, archived settings, snapshot, machine learning, deprecations, and the 9.4 and 9.5 changes in the table above. On es-node1 you see, among others:

```
  [PASS] Health: green
  [PASS] Every node runs 9.3.3
  [INFO] Upgrade order (plan.sh shows it any time):
      #   NODE                     IP               ROLES        VERSION   MASTER  STATE
      1   es-node2                 10.0.0.12        cdfhilmrstw  9.3.3             <- NEXT
      2   es-node3                 10.0.0.13        cdfhilmrstw  9.3.3
      3   es-node1                 10.0.0.11        cdfhilmrstw  9.3.3     elected
```

**Fix every `[FAIL]`.** The `[WARN]` lines are advice:

| Warning | What to do |
| --- | --- |
| No snapshot in the last 24 hours | Part 4 takes it on the upgrade day |
| Archived settings | `finish-es.sh` offers to remove them after the upgrade |
| You edited `jvm.options` | RPM keeps your file and writes `jvm.options.rpmnew`. Elastic's way: put your lines in `/etc/elasticsearch/jvm.options.d/heap.options` (or similar) and restore the original `jvm.options` |
| `cluster.initial_master_nodes` is set | Comment it out in `elasticsearch.yml` on that node before its upgrade |
| Disk above 85% | Free space first: a replica cannot come back to a node above the low watermark |
| Deprecation API: critical items | They are about version 10, not this upgrade |

## Part 4 — Snapshot (on the upgrade day, just before Part 5)

### 4.1 Only the first time: a snapshot repository

A filesystem repository needs **one shared folder (NFS)** mounted at the **same path on every Elasticsearch node**, writable by user `elasticsearch`, and listed in `path.repo`. If you have no repository yet, do this **days before** the upgrade:

1. Mount the share on every node, for example at `/mnt/es-backup`, and `chown elasticsearch:elasticsearch /mnt/es-backup`.
2. On every node, add to `/etc/elasticsearch/elasticsearch.yml`: `path.repo: ["/mnt/es-backup"]`.
3. Restart the nodes **one at a time**, waiting for green in between (`systemctl restart elasticsearch`, then `./plan.sh` shows the health).
4. Put `SNAPSHOT_DIR=/mnt/es-backup` in `env.sh` on every server. `snapshot.sh` registers the repository the first time.

### 4.2 es-node1 — take the snapshot

```bash
./snapshot.sh
```

It checks that every node can write to the repository, takes `pre-upgrade-9.5.7-<date>` with every index, the cluster state and every feature state (Kibana's saved objects, users and roles), and waits until it ends:

```
      state SUCCESS, 112 indices, 230 shards (0 failed), 384 s
      feature states: kibana, security, machine_learning, ...
  [PASS] Snapshot pre-upgrade-9.5.7-20261215-0810: SUCCESS. Write its name down: it is your way back
```

Write the name down. `./snapshot.sh --list` shows the last snapshots.

## Part 5 — Elasticsearch, one node at a time

**MultiExec off from here.** Each step runs in one tab.

### 5.1 Any tab — the order

```bash
./plan.sh
```

It lists the nodes in the order to upgrade them, with `<- NEXT` on the next one. Elastic's order: data nodes by tier, then the other non-master nodes, then the master-eligible nodes, the elected master last.

### 5.2 The next node — upgrade it

In the tab of the node that `plan.sh` marks `<- NEXT`:

```bash
./upgrade-es-node.sh --dry-run          # only the checks: this node's turn? cluster ready?
./upgrade-es-node.sh                    # the upgrade; it asks before it stops the node
```

What it does: checks the package, the cluster health and the order; turns on machine learning upgrade mode if you have anomaly jobs or datafeeds; pauses replica allocation (data nodes); flushes; stops Elasticsearch; `rpm -U` (your `elasticsearch.yml`, `jvm.options.d` and keystore stay); upgrades plugins; starts the node; waits until it is back with 9.5.7; turns allocation back on; waits for the shards. You see:

```
  [PASS] It is es-node2's turn (data node)
  [PASS] Cluster is green
  ...
== Upgrade
  [PASS] Replica allocation paused (the other nodes do not start copying this node's shards)
  [PASS] Flushed (faster recovery)
  [PASS] Elasticsearch stopped
  [PASS] elasticsearch upgraded to 9.5.7 (output: /var/log/elk-upgrade/rpm-elasticsearch-9.5.7-...log)
  [PASS] Elasticsearch started
  waiting for es-node2 to be in the cluster with 9.5.7 ...... ok (64s)
  [PASS] Shard allocation is back on (all)
  waiting for the shards to recover (green, or yellow while versions are mixed) .......... ok (310s)
  [INFO] Cluster is yellow: normal while other nodes still run 9.3.3 (replicas wait for a node with the new version)
  [INFO] Next node: es-node3. Run ./upgrade-es-node.sh on it.
Result: 15 passed, 0 warnings, 0 failed
```

**Yellow in the middle is normal.** A replica cannot be placed on a node that runs an older version than its primary, so some replicas wait until more nodes run 9.5.7. The script accepts "yellow with nothing moving". After the last node the cluster turns green.

### 5.3 The next nodes

Repeat 5.2 on each node that `plan.sh` marks `<- NEXT`, until the last one says:

```
  [INFO] That was the last node. Next, on any Elasticsearch node: ./finish-es.sh
```

The script refuses a node whose turn has not come (`Not es-node1's turn yet. Upgrade these first: ...`), and a node while shards are still recovering from the previous one.

**If a script stops half-way** (a `[ERROR]` line): the node may be stopped and replica allocation paused. Fix the cause the line names (for a start failure: `journalctl -u elasticsearch -n 50` and the log in `/var/log/elasticsearch/`), then run `./upgrade-es-node.sh` again on the same node: it finishes the job. Never start the next node before this one says `0 failed`.

## Part 6 — Finish Elasticsearch

### 6.1 es-node1 — close the rolling upgrade

```bash
./finish-es.sh
```

It checks that every node runs 9.5.7, sets shard allocation back to `all`, waits for **green**, turns machine learning upgrade mode off (the jobs and datafeeds run again), offers to remove archived settings (answer `y`), and shows the health report.

### 6.2 Cluster state encryption

**ALL ES**, MultiExec on (only the Elasticsearch tabs open, or type in each):

```bash
./cluster-state-encryption.sh add
```

It puts a random password (`cluster.state.encryption.password.v1`) and `cluster.state.encryption.active_password_id = v1` in the node's keystore. No restart. The password is per node and stays only in that keystore: you don't need to write it down.

Then **es-node1**, MultiExec off:

```bash
./cluster-state-encryption.sh reload
```

It asks whether `add` finished on all the nodes it lists (`y`), reloads the secure settings of every node **at once** (Elastic: never node by node), and checks each node:

```
  [PASS] 10.0.0.11: green, active_password_id=v1 metadata_password_id=v1
  [PASS] 10.0.0.12: green, active_password_id=v1 metadata_password_id=v1
  [PASS] 10.0.0.13: green, active_password_id=v1 metadata_password_id=v1
```

**Later, when you add a node to this cluster:** run `./cluster-state-encryption.sh add` on it **before** its first start.

## Part 7 — Kibana

Kibana has no rolling upgrade: an old and a new Kibana running together can lose saved objects. So every Kibana server stops first. **Kibana is down from 7.1 until 7.2 ends.**

### 7.1 Every Kibana server — stop

MultiExec on, only the Kibana tabs:

```bash
./upgrade-kibana.sh stop
```

### 7.2 One Kibana server, then the others — upgrade

kibana1, MultiExec off:

```bash
./upgrade-kibana.sh --dry-run
./upgrade-kibana.sh
```

It checks that every Elasticsearch node runs 9.5.7 and that **no other Kibana answers with the old version**, then upgrades the package (your `kibana.yml` and keystore stay), keeps Kibana in English (9.5 would follow the browser's language), starts Kibana and waits until it is **available** with 9.5.7. The first start migrates the saved objects: a few minutes, longer with many dashboards. You see:

```
  [PASS] Kibana on 10.0.0.22 does not answer (stopped)
  ...
  [PASS] Kibana 9.5.7 is available at http://127.0.0.1:5601
```

With more Kibana servers: once kibana1 says available, run `./upgrade-kibana.sh` on the others (they may go together).

In the browser: open Kibana, log in, and reload the page with **Ctrl+F5** if a page looks wrong (old files in the browser cache).

## Part 8 — Logstash

On each Logstash server, **one at a time** (the others keep taking events):

```bash
./upgrade-logstash.sh --dry-run
./upgrade-logstash.sh
```

It checks that Elasticsearch runs 9.5.7 and your pipelines for the 9.5 changes, stops Logstash (it finishes the events in flight), upgrades the package (`logstash.yml`, `pipelines.yml`, `conf.d` and the keystore stay), installs your offline plugin pack if you have one, **tests every pipeline's configuration**, starts Logstash and waits until every pipeline runs.

If the configuration test fails, Logstash stays stopped: the line it prints names the file and the problem. Fix it and run the script again.

## Part 9 — Final checks

**ALL**, MultiExec on:

```bash
./postcheck.sh
```

**Done when every tab says `0 failed`.** The first node of `ES_HOSTS` also checks the cluster: every node on 9.5.7, green, allocation on, ML upgrade mode off, model deployments started (for example E5), cluster state encryption on every node, the health report.

Then in Kibana:

- **Discover:** new events arrive from Logstash (look at the last 15 minutes).
- **Stack Management → License Management:** the license is still there.
- If you use E5 semantic search, in **Dev Tools**: `POST _inference/text_embedding/e5` with `{"input": "test"}` answers with a vector.

Beats and Elastic Agent senders keep working with 9.5.7: upgrade them later, at your own pace.

## Troubleshooting

The logs:

```bash
tail -n 100 /var/log/elasticsearch/es-prod.log      # your cluster's name .log
journalctl -u elasticsearch -n 50              # or kibana, logstash
tail -n 50 /var/log/kibana/kibana.log
tail -n 50 /var/log/logstash/logstash-plain.log
ls /var/log/elk-upgrade/                       # rpm output, plugin installs, Logstash config tests
```

| What you see | Why | What to do |
| --- | --- | --- |
| `$'\r': command not found` | Windows line endings | `sudo bash ~/upgrade-9.3.3-to-9.5.7/setup-bundle.sh.txt` again |
| `None of ES_HOSTS in env.sh is this server` | A missing or wrong address in `ES_HOSTS` | Fix `/opt/elk-upgrade/scripts/env.sh` on every server |
| `SHA-512 does NOT match` | The package arrived damaged | Upload it again |
| `rpm -K` warns about the signature, or `NOKEY` | RHEL 9 refuses Elastic's SHA-1 signed key | Nothing: the SHA-512 check protects the package |
| `Not es-node1's turn yet` | The order: the elected master goes last | `./plan.sh`, and upgrade the `<- NEXT` node |
| `Shards are still recovering from the last node` | The previous node's shards are still moving | Wait: `./plan.sh` until 0 initializing and 0 relocating |
| The node does not start after `rpm -U` | Usually a setting in `elasticsearch.yml` or `jvm.options` | The first `ERROR` in the log names it. Compare with the `.rpmnew` file. Then `./upgrade-es-node.sh` again |
| Waiting for the shards for a long time | Big shards are copied over the network | `GET _cat/recovery?active_only=true&v` in Dev Tools (or on a node with curl). It is safe to wait |
| Yellow after the last node | A replica cannot be placed | `GET _cluster/allocation/explain` names the reason (often a disk above 85%) |
| `Kibana on X still runs 9.3.3` | Another Kibana still runs | `./upgrade-kibana.sh stop` there |
| Kibana: `Kibana server is not ready yet` for long | The saved-object migration still runs, or it failed | `tail -f /var/log/kibana/kibana.log`. Don't start an old Kibana. A failed migration: the log names the object; restart Kibana after the fix |
| Logstash: `kafka ... partitioner` | Removed in 9.5 | Remove the `partitioner` line from that output |
| Logstash: `Couldn't find any output plugin named 'pipe'` | The plugin left the package in 9.5 | Offline pack (Appendix C), then `./upgrade-logstash.sh` again |
| `cluster_state_encryption` yellow | A node lacks the password, or the reload did not reach it | `./cluster-state-encryption.sh add` on that node, then `reload` |
| HTTP 503 when saving a connector or data source secret | No cluster state encryption password yet | Part 6.2 |

## The way back

Elasticsearch **cannot be downgraded**. Before the first node, stopping costs nothing. After the first node runs 9.5.7:

- **The usual answer is forward:** fix what failed and finish the upgrade. Elastic supports the mixed state only during the upgrade, so do not leave the cluster half-way for long.
- **A real way back** means a new 9.3.3 cluster (empty data folders, the 9.3.3 RPMs), then restoring the snapshot of Part 4 into it: `POST _snapshot/backup/<name>/_restore` with `"include_global_state": true`. Everything indexed after the snapshot is lost, unless the senders can send it again.
- **Kibana alone failed** (the cluster is fine): Kibana's saved objects are in Elasticsearch. Fix the cause in `kibana.log` and start Kibana 9.5.7 again. To go back to the old saved objects, restore only the `kibana` feature state from the snapshot, with every Kibana stopped.
- **Logstash alone failed:** its pipelines are files, so `rpm -Uvh --oldpackage logstash-9.3.3-x86_64.rpm` brings the old version back (keep the 9.3.3 RPM until the upgrade is done). Elastic does not document Logstash downgrades: with a persistent queue, let it drain first (`queue.drain: true`), and try it on a test server.

## Appendix A — The scripts

| Script | Where | What it does |
| --- | --- | --- |
| `setup-bundle.sh` | every server | Real file names, Linux line endings, packages into `packages/`, everything to `/opt/elk-upgrade` |
| `precheck.sh` | every server | Read-only. This server: version, new package, space, settings, plugins, Logstash pipelines. On the first node of `ES_HOSTS`: the cluster, the upgrade order, and the 9.4/9.5 changes. `./precheck.sh cluster` checks only the cluster, from anywhere |
| `snapshot.sh` | one Elasticsearch node | Registers the repository the first time, checks it, takes `pre-upgrade-<version>-<date>` and waits for it. `--list` shows the last ones |
| `plan.sh` | any server | Read-only: the order of the nodes, which are done, which is next, health, allocation, ML upgrade mode, Kibana servers |
| `upgrade-es-node.sh` | each Elasticsearch node, in order | Rolling upgrade of this node. `--dry-run` only checks, `--yes` doesn't ask |
| `finish-es.sh` | one Elasticsearch node | After the last node: allocation, green, ML upgrade mode off, archived settings, health report |
| `cluster-state-encryption.sh` | every Elasticsearch node | `add` on each node, `reload` once, `check` any time |
| `upgrade-kibana.sh` | every Kibana server | `stop` on all of them first, then the upgrade on each |
| `upgrade-logstash.sh` | each Logstash server | Upgrade, offline plugin pack, configuration test, start |
| `postcheck.sh` | every server | Read-only: everything after the upgrade |
| `lib.sh` | — | Shared helpers |

The PDF of this runbook has every script in full (Appendix D), to read inside the air gap. Conventions: every check prints `[PASS]`, `[WARN]` or `[FAIL]`; exit code 0 means no FAIL. The scripts need only what RHEL 9 has: bash, curl, openssl and the Python 3 of `dnf`. Passwords never go on a command line, so they never show in `ps`.

## Appendix B — Make the .txt bundle from GitHub

When the scripts change in git: on GitHub, **Code → Download ZIP**, extract it to Downloads, then in PowerShell:

```powershell
$src = "$HOME\Downloads\elasticsearch-main\rhel-vms\upgrade-9.3.3-to-9.5.7"
$out = "C:\elastic-transfer\upgrade-9.3.3-to-9.5.7"
Remove-Item $out -Recurse -Force -ErrorAction SilentlyContinue
Copy-Item $src $out -Recurse
Get-ChildItem $out -Recurse -Force -File -Filter '.*' | Remove-Item     # .shellcheckrc and similar
Remove-Item "$out\pdf" -Recurse -Force -ErrorAction SilentlyContinue   # the PDFs travel alone
Get-ChildItem $out -Recurse -File -Include *.sh, *.md | Rename-Item -NewName { $_.Name + ".txt" }
Copy-Item "$out\scripts\env.example.sh.txt" "$out\scripts\env.sh.txt"
Compress-Archive $out "C:\elastic-transfer\upgrade-9.3.3-to-9.5.7-bundle-txt.zip" -Force
```

## Appendix C — A Logstash offline plugin pack

Needed only when `precheck.sh` says a plugin is not in the 9.5.7 package (for example `pipe`, which left the package in 9.5, or a plugin you installed yourself). On a Linux machine **with internet**, with Logstash 9.5.7 unpacked from the `.tar.gz` (`https://artifacts.elastic.co/downloads/logstash/logstash-9.5.7-linux-x86_64.tar.gz`):

```bash
cd logstash-9.5.7
bin/logstash-plugin install logstash-output-pipe                  # the plugins you need
bin/logstash-plugin prepare-offline-pack --output /tmp/logstash-offline-plugins-9.5.7.zip logstash-output-pipe
```

Carry `logstash-offline-plugins-9.5.7.zip` in, upload it to the Logstash server's home folder before Part 2.3: `setup-bundle.sh` puts it in `packages/plugins/`, and `upgrade-logstash.sh` installs it after the package.

## Sources

- [Elastic: Upgrade Elasticsearch (rolling upgrade)](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/elasticsearch)
- [Elastic: Plan your upgrade](https://www.elastic.co/docs/deploy-manage/upgrade/plan-upgrade) and [Prepare to upgrade](https://www.elastic.co/docs/deploy-manage/upgrade/prepare-to-upgrade)
- [Elastic: Upgrade paths (a later version may be reached from any earlier one released before it)](https://www.elastic.co/docs/deploy-manage/upgrade)
- [Elastic: Upgrade Kibana](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/kibana)
- [Elastic: Upgrade ingest components](https://www.elastic.co/docs/deploy-manage/upgrade/ingest-components) and [Upgrading Logstash using package managers](https://www.elastic.co/docs/reference/logstash/upgrading-using-package-managers)
- [Elastic: Cluster state encryption (9.5+)](https://www.elastic.co/docs/reference/elasticsearch/cluster-state-encryption-key)
- [Elastic: Elasticsearch breaking changes](https://www.elastic.co/docs/release-notes/elasticsearch/breaking-changes) and [known issues](https://www.elastic.co/docs/release-notes/elasticsearch/known-issues)
- [Elastic: Kibana breaking changes](https://www.elastic.co/docs/release-notes/kibana/breaking-changes)
- [Elastic: Logstash breaking changes](https://www.elastic.co/docs/release-notes/logstash/breaking-changes)
- [Elastic: Reload secure settings](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-nodes-reload-secure-settings) and [elasticsearch-keystore](https://www.elastic.co/docs/reference/elasticsearch/command-line-tools/elasticsearch-keystore)
