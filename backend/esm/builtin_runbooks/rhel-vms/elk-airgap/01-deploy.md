---
topic: Deploy a cluster
platform: vms
kind: runbook
order: 1
---

# Runbook: Elasticsearch, Kibana and Logstash on RHEL VMs (air-gapped)

Written 2026-12-06, made simpler 2026-12-08, own certificates and data move added 2026-12-09. For version 9.3.3. The version is one line in `env.sh`, so the same steps install a later version too. Based on Elastic's [self-managed tutorial](https://www.elastic.co/docs/deploy-manage/deploy/self-managed/tutorial-self-managed-install).

## How this works (read once)

- You work from your Windows computer in **MobaXterm**, with **one SSH tab per server**. The servers don't need SSH to each other.
- The **same folder** goes on all 5 servers, at `/opt/elk-airgap`. One file in it, `env.sh`, lists your 5 servers. Every script reads it and works out by itself which server it is running on.
- Each step below says **where** to type it: a server name, or **ALL 5**. For ALL 5, switch on MobaXterm's **MultiExec** button: what you type then goes to every open tab at once.
- Every script ends with a line like `Result: 14 passed, 1 warnings, 0 failed`. **Go on only when it says `0 failed`.** A `[FAIL]` line says what is wrong: fix it and run the same command again. Running a script twice is always safe.

| Server (example name) | What it runs | Example IP |
| --- | --- | --- |
| es-node1 | Elasticsearch, the node that starts the cluster | 10.0.0.11 |
| es-node2 | Elasticsearch | 10.0.0.12 |
| es-node3 | Elasticsearch | 10.0.0.13 |
| kibana1 | Kibana (the web interface) | 10.0.0.21 |
| logstash1 | Logstash (receives logs, sends them on to Elasticsearch) | 10.0.0.31 |

## Part 1 — Prepare the files (on Windows)

### 1.1 On the internet side: get 2 things

**The bundle:** `elk-airgap-bundle-txt.zip`. Every file in it ends in `.txt`, so it passes a transfer system that only accepts text. Appendix C shows how to make it from GitHub after the scripts change.

**The packages:** in PowerShell, this downloads 7 files into `C:\elastic-transfer\elk-rpm-9.3.3` and checks them:

```powershell
$v   = "9.3.3"                                             # the version you want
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

You should see 3 lines that end in `OK`. Carry the zip and the 7 files into the air gap.

What the 7 files are: 3 packages (`.rpm`), 3 checksum files (`.rpm.sha512`) that prove each package arrived whole, and `GPG-KEY-elasticsearch`. That last one is Elastic's public signing key, a small text file of about 2 KB. With it, the install also checks that Elastic signed the package. It is **optional**: without it the scripts show a `[WARN]` and still check the SHA-512 checksum. If your transfer accepts only `.txt` files, rename it `GPG-KEY-elasticsearch.txt` (and the checksum files `...rpm.sha512.txt`): `setup-bundle.sh` gives them their names back.

### 1.2 Inside the air gap: fill in env.sh

1. Right-click `elk-airgap-bundle-txt.zip` → **Extract All**. You get a folder `elk-airgap`.
2. Open `elk-airgap\scripts\env.sh.txt` in Notepad and change these lines to your values. Keep the same format: names and IPs in brackets, separated by spaces, in the same order.

   ```bash
   ELASTIC_VERSION=9.3.3
   CLUSTER_NAME=es-prod
   ES_NAMES=(es-node1 es-node2 es-node3)        # any names you like for the 3 nodes
   ES_IPS=(10.0.0.11 10.0.0.12 10.0.0.13)       # their IPs, same order; the FIRST one starts the cluster
   KIBANA_NAME=kibana1
   KIBANA_IP=10.0.0.21
   LOGSTASH_NAME=logstash1
   LOGSTASH_IP=10.0.0.31
   ```

   Two optional lines: `ES_DATA_DIR` if Elasticsearch gets its own mounted data disk (for example `/data/elasticsearch`; to change it after the install, see "Move the data to another folder"), and `ES_SNAPSHOT_DIR` for a shared NFS folder mounted at the same path on the 3 nodes (backups; needed before upgrades). Leave the rest as it is.
3. Save. `env.sh` has names and IPs only, no passwords.

## Part 2 — Put the files on the 5 servers (MobaXterm)

**2.1 Open 5 tabs**, one SSH session per server, and close any other tabs: MultiExec types into every open tab.

**2.2 Upload.** In each tab, the **Sftp** panel on the left shows your home folder on that server. Drag these from Windows Explorer into it:

| Tab | Drag in |
| --- | --- |
| es-node1, es-node2, es-node3 | the `elk-airgap` folder, `elasticsearch-9.3.3-x86_64.rpm`, `elasticsearch-9.3.3-x86_64.rpm.sha512`, `GPG-KEY-elasticsearch` (optional) |
| kibana1 | the `elk-airgap` folder, `kibana-9.3.3-x86_64.rpm`, `kibana-9.3.3-x86_64.rpm.sha512`, `GPG-KEY-elasticsearch` (optional) |
| logstash1 | the `elk-airgap` folder, `logstash-9.3.3-x86_64.rpm`, `logstash-9.3.3-x86_64.rpm.sha512`, `GPG-KEY-elasticsearch` (optional) |

**2.3 ALL 5** — switch **MultiExec** on, then type:

```bash
sudo bash ~/elk-airgap/setup-bundle.sh.txt
```

It renames the files back from `.txt`, removes Windows line endings, moves the packages into `/opt/elk-airgap/packages`, copies everything to `/opt/elk-airgap`, and tells you which server it is on. In each tab you should see:

```
  [OK]   This server is es-node2 (10.0.0.12): Elasticsearch node 2 of 3
  [OK]   Its package is here: elasticsearch-9.3.3-x86_64.rpm + .sha512
  [OK]   GPG-KEY-elasticsearch is here: the install also checks Elastic's signature
Ready. Next:
```

If a tab says `None of this server's IPs ... is in env.sh`, an IP in `env.sh` is wrong. Fix it with `sudo vi /opt/elk-airgap/scripts/env.sh` **on all 5 servers**, because the file must be the same everywhere.

## Part 3 — Install

### 3.1 ALL 5 — check the servers

MultiExec stays on:

```bash
sudo -i
cd /opt/elk-airgap/scripts
./preflight.sh
```

It only reads, and changes nothing. Fix every `[FAIL]`. `[WARN]` lines are advice: swap and `vm.max_map_count` warnings are fixed by the next step.

### 3.2 ALL 5 — prepare the servers

```bash
./prepare-os.sh
```

It opens the firewall ports each server needs. On the Elasticsearch nodes it also turns swap off and sets `vm.max_map_count`.

### 3.3 ALL 5 — check the network

```bash
./check-network.sh
```

Each server tries every port it will need. Nothing is installed yet, so `REFUSED` is **good**: the other server answered. `NOROUTE` or `TIMEOUT` is a block: run `./prepare-os.sh` on the server it names, or ask the network team to open that path.

**Now switch MultiExec off.** The next steps run on one server at a time.

### 3.4 es-node1 — start the cluster

```bash
./install-elasticsearch.sh
```

It takes a few minutes. At the end it shows two things. Copy both into Notepad on your computer:

- **The elastic password** (`Password of the elastic user: ...`). It is the admin password of the whole cluster, and it is stored nowhere else: put it in your password vault. Every later step asks for it.
- **The cluster CA fingerprint** (a long `AB:CD:12:...` line). Kibana and Logstash ask you to compare it in 3.8 and 3.9.

### 3.5 es-node1, then es-node2 — add node 2

In the **es-node1** tab:

```bash
./node-token.sh
```

Copy the long token line it prints. Then in the **es-node2** tab:

```bash
./install-elasticsearch.sh
```

1. It installs the package. Ignore the password that this install prints: this node will use the cluster's password.
2. It asks for the token: paste it and press Enter. (What you paste at a password or token question does not show on screen.)
3. It asks `Do you want to continue with the reconfiguration process [y/N]`: type `y`.
4. It asks for the elastic password: paste the one from 3.4.

It ends with the list of nodes in the cluster, now 2.

### 3.6 es-node1, then es-node3 — add node 3

The same as 3.5: `./node-token.sh` in es-node1 for a **new** token (each token works for one node, for 30 minutes), then `./install-elasticsearch.sh` in es-node3.

### 3.7 es-node1 — finish the cluster

```bash
./finish-cluster.sh
```

It checks that all 3 nodes joined, closes the start-up setting, and prints the full cluster check. You should see:

```
  [PASS] Health: green
  [PASS] 3 nodes
  [PASS] es-node1     10.0.0.11       9.3.3    cdfhilmrstw  heap 7.8gb  of 15.6gb RAM  <- elected master
  [PASS] es-node2     10.0.0.12       9.3.3    cdfhilmrstw  heap 7.8gb  of 15.6gb RAM
  [PASS] es-node3     10.0.0.13       9.3.3    cdfhilmrstw  heap 7.8gb  of 15.6gb RAM
  ...
Result: ... 0 failed
```

`cdfhilmrstw` means the node has every role.

### 3.8 kibana1 — install Kibana

```bash
./install-kibana.sh
```

1. It shows the CA fingerprint the cluster presents and asks `Is it the same?`. Compare it with the one from 3.4. Same: type `y`.
2. It asks for the elastic password: paste it.
3. Kibana's first start takes 1–3 minutes. The script waits, then runs the Kibana checks.

Open `http://<KIBANA_IP>:5601` in your browser and log in as `elastic`.

### 3.9 logstash1 — install Logstash

```bash
./install-logstash.sh
```

The same two questions as in 3.8. The configuration test takes about a minute. At the end, the script sends a test event through Logstash and finds it in Elasticsearch:

```
  [PASS] The test event is in Elasticsearch (data stream logs-logstash-default)
```

### 3.10 ALL 5 — final check

MultiExec on:

```bash
./check.sh
```

Each server checks its own service and the whole cluster. It asks for the elastic password: paste it once and MultiExec sends it to all 5 tabs (if a tab still waits, paste it there too). **Done when all 5 tabs say `0 failed`.**

## Part 4 — Send logs

**Point a Beats sender at Logstash.** In `filebeat.yml` (Winlogbeat and Metricbeat use the same block):

```yaml
output.logstash:
  hosts: ["<LOGSTASH_IP>:5044"]
# and comment out the whole output.elasticsearch section: Beats send to one output only
```

Then on the sender: `filebeat test output`.

**See them in Kibana:** **Discover → Create a data view**, name `logs-logstash`, index pattern `logs-logstash-*`, timestamp `@timestamp`.

**Your own Logstash pipeline:** edit `/etc/logstash/conf.d/main.conf` on logstash1, then `systemctl restart logstash` and `./check.sh`.

## Part 5 — Your own certificates for Elasticsearch (optional)

After this part, port 9200 presents your organization's certificates, so every computer that trusts your CA trusts Elasticsearch too. Port 9300, between the nodes, keeps the automatic certificates: only the 3 nodes ever see it. Kibana in the browser stays `http://`.

**What you need:**

- **One PFX file per Elasticsearch node** (`.pfx` or `.p12`), with its password. It holds that node's private key and a certificate that names the node's IP (a DNS name too is fine).
- **Your CA certificate**: the root CA, plus the intermediate CA if your certificates have one, as `.cer`, `.crt` or `.pem`. If you don't have it as a file, the PFX often contains it: 5.2 saves it for you.

**The order**, so that nothing loses its connection: first all 5 servers learn to trust your CA next to the cluster's own CA. Then the nodes switch, one at a time.

### 5.1 Upload

**Servers set up before 2026-12-09 need the newer scripts first.** Upload the new `elk-airgap` folder to all 5 servers, as in 2.2, and run `sudo bash ~/elk-airgap/setup-bundle.sh.txt` on all 5. Each server keeps its own `env.sh` as long as you didn't edit `env.sh.txt` in the new folder.

Then:

| Tab | Drag into the home folder |
| --- | --- |
| es-node1, es-node2, es-node3 | **that node's own** PFX file, and your CA file |
| kibana1, logstash1 | your CA file |

If your transfer accepts only `.txt` files, add `.txt` to the names and take it off on the server, for example `mv ~/root-ca.cer.txt ~/root-ca.cer`.

### 5.2 es-node1 — look at a PFX (optional, changes nothing)

```bash
cd /opt/elk-airgap/scripts
./use-own-cert.sh check ~/es-node1.pfx
```

It asks for the PFX password, then shows what the certificate names, who issued it, until when it is valid, and whether it names this node's IP. If the file contains CA certificates, it saves them in `/opt/elk-airgap/certs/ca-from-pfx.crt`. No CA file of your own? Download that file in MobaXterm's Sftp panel, and use it as your CA file in 5.1 and 5.3.

### 5.3 ALL 5 — trust your CA

MultiExec on, as root, from `/opt/elk-airgap/scripts`:

```bash
./use-own-cert.sh trust ~/root-ca.cer
```

Use your CA file's name. With an intermediate CA, list both: `./use-own-cert.sh trust ~/root-ca.cer ~/issuing-ca.cer`. On kibana1 and logstash1 it restarts the service once to load your CA, and waits until it is back (Kibana takes 1–3 minutes). Every tab must end with `0 failed`.

### 5.4 Each Elasticsearch node, one at a time — switch

MultiExec off. In the **es-node2** tab:

```bash
./use-own-cert.sh install ~/es-node2.pfx
```

1. It asks for the PFX password, then checks the certificate: the right node, signed by your CA, still valid. A file of another node is refused.
2. It asks for the elastic password, and whether `trust` finished on all servers: type `y`.
3. It stores the PFX as `/etc/elasticsearch/certs/own/http.p12`, puts its password in the Elasticsearch keystore, restarts the node, and checks that 9200 now presents your certificate. If Elasticsearch refuses the certificate, the script switches the node back to the automatic one by itself and shows you the reason.
4. It asks whether to delete the uploaded PFX from your home folder. It holds the private key, and the script keeps its own copy: type `y`.

Wait for `Cluster is green`, then do the same in the **es-node3** tab, then **es-node1**.

### 5.5 ALL 5 — check

```bash
./check.sh
```

All tabs `0 failed`. The TLS lines now verify your certificates, and the certificate line shows when yours expire.

**Later:**

- **Renewing:** the same as 5.4 with the new PFX, one node at a time.
- **Back to the automatic certificate** on a node: `./use-own-cert.sh undo` there.
- **Adding a node** to the cluster: `node-token.sh` needs the automatic certificate on es-node1. Run `./use-own-cert.sh undo` there, make the token, then install your certificate again.

## Move the data to another folder (for example /data/elasticsearch)

The script moves each node's data for you, one node at a time, while the other two keep the cluster running.

1. **On the 3 Elasticsearch nodes,** check that the data disk is mounted: `findmnt /data` must show it. Otherwise the data would land on the system disk (the script warns about that too).
2. **ALL 5, MultiExec on, as root:** change `ES_DATA_DIR` in `env.sh`, which must stay the same on all 5 servers:
   ```bash
   sed -i 's|^ES_DATA_DIR=.*|ES_DATA_DIR=/data/elasticsearch|' /opt/elk-airgap/scripts/env.sh
   ```
   Change `env.sh.txt` on your Windows computer too, so a later upload keeps it.
3. **MultiExec off. In the es-node2 tab:**
   ```bash
   cd /opt/elk-airgap/scripts
   ./install-elasticsearch.sh
   ```
   It finds the data in the old folder, checks the free space and that the cluster is green, and asks `Move it now?`: type `y`. It pauses replica allocation, stops Elasticsearch, copies the data, starts the node on the new folder, turns allocation back on, and waits for green. Then it asks whether to delete the old copy: type `y` (or `n` to keep it as a backup for now).
4. **Do the same on es-node3, then es-node1.** Wait for green between nodes.

The script never starts a node on an empty folder when that node has run before: it stops and tells you where the data is. That protects against a typo in `ES_DATA_DIR`.

## Upgrade to a new version later

**From 9.3.3 to 9.5.7** there is a full runbook, for any number of nodes and Kibana servers, with its own scripts ([with scripts](../upgrade-9.3.3-to-9.5.7/01-upgrade-with-scripts.md)) or by hand ([manual](../upgrade-9.3.3-to-9.5.7/02-upgrade-manual.md)). The short way below, with `upgrade.sh`, still works for the cluster this runbook built.

1. **Read the release notes** of the new version: breaking changes, and anything to do after the upgrade. Within 9.x Elasticsearch upgrades one node at a time. A new major version has its own rules: read Elastic's upgrade guide for it first. Elasticsearch cannot be downgraded.
2. **Download** the new packages with the PowerShell in 1.1, with the new version in `$v`.
3. **Upload** each server's new package (+ `.sha512`) to its home folder in MobaXterm, as in 2.2. Then, **ALL 5** (MultiExec, as root), with your new version:
   ```bash
   bash /opt/elk-airgap/setup-bundle.sh
   sed -i 's/^ELASTIC_VERSION=.*/ELASTIC_VERSION=9.5.7/' /opt/elk-airgap/scripts/env.sh
   ```
4. **Take a snapshot** if you set `ES_SNAPSHOT_DIR`. On es-node1, register the repository the first time, then take a snapshot:
   ```bash
   CA=/etc/elasticsearch/certs/http_ca.crt
   curl -s --cacert $CA -u elastic -X PUT https://localhost:9200/_snapshot/backup -H 'Content-Type: application/json' \
     -d '{"type":"fs","settings":{"location":"<ES_SNAPSHOT_DIR>"}}'           # first time only
   curl -s --cacert $CA -u elastic -X PUT "https://localhost:9200/_snapshot/backup/before-$(date +%Y%m%d)?wait_for_completion=true"
   ```
5. **Elasticsearch, one node at a time** (MultiExec off). In each node's tab, first the dry run, which changes nothing and tells you whether this node may go now (the elected master goes last), then the upgrade:
   ```bash
   cd /opt/elk-airgap/scripts
   ./upgrade.sh --dry-run
   ./upgrade.sh
   ```
   Until the last node is done, the cluster may stay yellow. That is normal and the script accepts it. If the script stops half-way, fix the cause and run it again: it finishes the job.
6. **kibana1:** `./upgrade.sh`. It refuses until all 3 nodes run the new version.
7. **logstash1:** `./upgrade.sh`.
8. **ALL 5:** `./check.sh`.
9. **9.5 and later only:** Elasticsearch 9.5 adds cluster state encryption. An upgraded cluster stays healthy without it, but reports that it is not configured. After the last node, on **each** node (Elastic's [cluster state encryption](https://www.elastic.co/docs/reference/elasticsearch/cluster-state-encryption-key) page):
   ```bash
   /usr/share/elasticsearch/bin/elasticsearch-keystore add cluster.state.encryption.password.v1
   /usr/share/elasticsearch/bin/elasticsearch-keystore add cluster.state.encryption.active_password_id   # type: v1
   ```
   Then once, on es-node1:
   ```bash
   curl -s --cacert /etc/elasticsearch/certs/http_ca.crt -u elastic -X POST https://localhost:9200/_nodes/reload_secure_settings
   ```

## Troubleshooting

The logs:

```bash
tail -n 100 /var/log/elasticsearch/<CLUSTER_NAME>.log
journalctl -u elasticsearch -n 50          # or kibana, logstash
tail -n 50 /var/log/kibana/kibana.log
tail -n 50 /var/log/logstash/logstash-plain.log
ls /var/log/elk-airgap/                    # install output and the Logstash config test
```

| What you see | Why | What to do |
| --- | --- | --- |
| `$'\r': command not found` | Windows line endings | `sudo bash ~/elk-airgap/setup-bundle.sh.txt` again: it removes them |
| `None of this VM's IPs is in env.sh` | Wrong IP in `env.sh` | Fix `/opt/elk-airgap/scripts/env.sh` on all 5 servers |
| `GPG-KEY-elasticsearch is not in ... (optional)` (WARN) | You did not upload Elastic's key | Nothing, or download it (1.1) for the signature check too. The SHA-512 check protects the package |
| `rpm refused Elastic's signing key` (WARN) | RHEL 9 and later reject SHA-1 signed keys, and Elastic's key is one | Nothing: the SHA-512 check protects the package |
| `SHA-512 does NOT match` | The package arrived damaged | Upload it again |
| Node 1 does not start; the log mentions bootstrap checks | A system setting is too low | `./prepare-os.sh`; the log names the setting |
| Join: `No address in the token is reachable` | Node 2 cannot reach node 1 on 9200 | `./check-network.sh` on node 2; `./prepare-os.sh` on node 1 |
| Join: token expired or invalid | Tokens last 30 minutes, one node each | `./node-token.sh` on node 1 for a new one, then the install again |
| Join: `this node has started before, so it cannot be enrolled` | The node was started without a token | "Start over on one server" below, then 3.5 |
| A node is up but not in the cluster | Port 9300 blocked | `./check-network.sh` on both nodes |
| Kibana or Logstash: `Could not get the CA from the cluster` | No terminal to ask in, or no node answered on 9200 | Copy the CA by hand: in the es-node1 tab, `cat /opt/elk-airgap/certs/http_ca.crt` and copy all lines. In the kibana1 or logstash1 tab, `mkdir -p /opt/elk-airgap/certs && vi /opt/elk-airgap/certs/http_ca.crt`, paste, save. Run the install again |
| `TLS to <ip>:9200: ... IP address mismatch` | The node's IP changed after its install | Give the server back its old IP, or start over on that node |
| `cluster.initial_master_nodes is still set` | 3.7 not done | `./finish-cluster.sh` on es-node1 |
| Health yellow | A replica cannot be placed, often because a disk is above 85% | The disk lines of `./check.sh`; `GET _cluster/allocation/explain` in Kibana Dev Tools |
| Kibana: "Kibana server is not ready yet" for minutes | Kibana cannot use Elasticsearch | `./check.sh` on kibana1; `tail /var/log/kibana/kibana.log` |
| Logstash: config test failed | An error in a `conf.d` file | The log file it names in `/var/log/elk-airgap/` shows the line |
| Logstash log: 401 from Elasticsearch | Logstash's stored password no longer matches | `./install-logstash.sh --rotate-password` |
| Logstash log: 403 | The pipeline writes to an index outside `logs-*`, `logstash-*`, `ecs-logstash-*` | Use a name under those |
| Upgrade stopped half-way | The node did not come back in time | Fix it, then `./upgrade.sh` again on that node |
| Lost the elastic password | — | On any node: `/usr/share/elasticsearch/bin/elasticsearch-reset-password -u elastic -i` |
| `use-own-cert.sh`: `This is es-node2's certificate, not es-node1's` | The PFX of another node | Upload the right node's PFX |
| `use-own-cert.sh`: `Not accepted against your CA` | `trust` got a different CA than the one that issued the certificate, or is missing the intermediate | `./use-own-cert.sh check` shows the issuer; run `trust` again with the root and the intermediate CA |
| `use-own-cert.sh`: `keystore password was incorrect` | Wrong PFX password | Run it again and type the right one |

## Start over on one server

For a server that went wrong during the install, before it holds data you need. **This deletes what Elasticsearch, Kibana or Logstash stored on that server, and cannot be undone.** Run only the block for that server's role, as root.

```bash
# Elasticsearch node
systemctl stop elasticsearch; rpm -e elasticsearch
rm -rf /etc/elasticsearch /etc/sysconfig/elasticsearch.rpmsave /var/log/elasticsearch /var/lib/elasticsearch-tmp
find /var/lib/elasticsearch -mindepth 1 -delete      # the data: use your ES_DATA_DIR if you set one

# Kibana
systemctl stop kibana; rpm -e kibana; rm -rf /etc/kibana /var/lib/kibana /var/log/kibana

# Logstash
systemctl stop logstash; rpm -e logstash; rm -rf /etc/logstash /var/lib/logstash /var/log/logstash /etc/sysconfig/logstash
```

Then run that server's install step again. Starting over on es-node1 means a new cluster, so start over on all 3 nodes.

## Appendix A — What the scripts do

| Script | Where | What it does |
| --- | --- | --- |
| `setup-bundle.sh` | every server | Real file names, Linux line endings, packages into `packages/`, everything to `/opt/elk-airgap` |
| `preflight.sh` | every server | Read-only: OS, CPU, RAM, disk, swap, time sync, `/tmp`, free ports, package checksums |
| `prepare-os.sh` | every server | firewalld: 9200 open and 9300 only between the 3 nodes, 5601 on Kibana, 5044 on Logstash. On the nodes: swap off (also in `/etc/fstab`), `vm.max_map_count=1048576`, `vm.swappiness=1` |
| `check-network.sh` | every server | Tests each port this server needs. `--all` tests every port of every server; `HOST:PORT` tests one |
| `install-elasticsearch.sh` | each node | Checks the package (SHA-512, Elastic's key, signature), installs it, joins nodes 2 and 3 with the token, writes the settings, starts the node, and checks it. Run again after a change in `env.sh`: it applies it, and moves the data when `ES_DATA_DIR` changed |
| `node-token.sh` | es-node1 | Prints a node enrollment token |
| `finish-cluster.sh` | es-node1 | Removes `cluster.initial_master_nodes` once all nodes joined (no restart needed), then checks the cluster |
| `install-kibana.sh` | kibana1 | Gets the CA, creates a service token for Kibana and its 3 encryption keys in the Kibana keystore, connects Kibana to **all 3 nodes**, air-gap settings, `monitoring.ui.ccs.enabled: false`, start, check |
| `install-logstash.sh` | logstash1 | Gets the CA, creates role `logstash_writer` and user `logstash_internal` (random password, kept only in the Logstash keystore), disk queue, pipeline `/etc/logstash/conf.d/main.conf`, config test, start, test event |
| `check.sh` | any server | Service, ports, health, nodes, roles, master, disks, TLS per node, certificate expiry. `./check.sh cluster` checks only the cluster |
| `upgrade.sh` | each server in turn | Rolling upgrade to the version in `env.sh` |
| `use-own-cert.sh` | every server (Part 5) | Your own certificates for 9200: `check` a PFX, `trust` your CA, `install` a node's PFX, `undo` |
| `remote.sh` | Linux jump host | The other way of working: see Appendix B |

**Security.** It is the RPM's own automatic setup, as in Elastic's tutorial. Node 1 creates a CA, every node gets certificates from it, 9200 is HTTPS, and the nodes use TLS between them. Kibana and Logstash check the certificates fully, including each node's IP. Browsers reach Kibana over `http://` on 5601. Part 5 switches 9200 to your organization's certificates. Your only password is `elastic`. Kibana's token and Logstash's password live in their keystores.

**Settings files.** The scripts write their settings at the end of `elasticsearch.yml`, `kibana.yml` and `logstash.yml`, between two lines that start with `# ----- BEGIN elk-airgap` and `# ----- END elk-airgap`. A line with the same setting elsewhere in the file is commented out with `#elk-airgap# `. The file is backed up before each change. To change a value, change `env.sh` and run the script again. On es-node1 the block looks like this:

```yaml
cluster.name: es-prod
node.name: es-node1
path.data: /var/lib/elasticsearch
transport.host: 10.0.0.11              # one fixed IP: the nodes find each other on it
http.host: 0.0.0.0                     # clients may use any interface, including localhost
http.publish_host: 10.0.0.11
discovery.seed_hosts: ["10.0.0.11:9300", "10.0.0.12:9300", "10.0.0.13:9300"]
cluster.initial_master_nodes: ["es-node1"]   # first start only; finish-cluster.sh removes it
ingest.geoip.downloader.enabled: false # air gap: no GeoIP downloads
```

**Compared with a cluster set up by hand.** Settings you may see elsewhere, and what the scripts do instead:

| By hand, often | Here | Why |
| --- | --- | --- |
| `network.host: 0.0.0.0` | `transport.host: <node IP>`, `http.host: 0.0.0.0`, `http.publish_host: <node IP>` | Same for clients: HTTP listens everywhere. Transport is pinned to one IP, so on a server with several network cards each node announces the right address. `http.publish_host` does the same for clients that discover the nodes. |
| `discovery.seed_hosts` with host names | The same, with IPs | Both work. IPs don't depend on DNS, and air gaps often have none. |
| Kibana encryption keys in `kibana.yml` | In the Kibana keystore (`kibana-keystore list` shows them) | Same effect, and the keys are not in a plain-text file. |
| No `server.publicBaseUrl` | `server.publicBaseUrl` | Kibana warns without it, and uses it for links in alerts and reports. |
| No `xpack.fleet.isAirGapped` | `xpack.fleet.isAirGapped: true` | Fleet then stops trying to reach Elastic's package registry on the internet. |
| `server.port` left out | `server.port: 5601` | The default, written out. |

**Two choices that differ from Elastic's tutorial.** Transport binds to the node's IP, not `0.0.0.0`: on a server with two network cards, the node then announces the right address to the others. Kibana is connected without the browser enrollment, because the browser enrollment lists only one node and Kibana would lose Elasticsearch whenever that node is down. The script lists all 3.

**Network paths** (`check-network.sh` tests them):

| From | To | Port |
| --- | --- | --- |
| Each Elasticsearch node | The other two | 9300 |
| es-node2, es-node3 | es-node1 | 9200 (joining) |
| Kibana, Logstash | All 3 nodes | 9200 |
| Users' browsers | Kibana | 5601 |
| Beats senders | Logstash | 5044 |
| Admins and applications | All 3 nodes | 9200 |

**Suggested sizes:** Elasticsearch 4 CPU, 16 GB RAM and a data disk; Kibana and Logstash 2 CPU and 4 GB each. `preflight.sh` warns below the minimums in `env.sh`.

## Appendix B — Other ways of working

- **A Linux jump host instead of MobaXterm.** If one Linux server reaches the 5 servers over SSH with sudo, put the folder there. `scripts/remote.sh copy` copies it to all 5. `scripts/remote.sh run preflight.sh` (or any script) runs a script on all 5, one after another. `scripts/remote.sh ca` copies the CA. The install steps ask questions, so run those in each server's own session.
- **Downloading on Linux instead of Windows:**
  ```bash
  v=9.3.3
  for p in elasticsearch kibana logstash; do
    curl -fLO https://artifacts.elastic.co/downloads/$p/$p-$v-x86_64.rpm
    curl -fLO https://artifacts.elastic.co/downloads/$p/$p-$v-x86_64.rpm.sha512
  done
  curl -fLO https://artifacts.elastic.co/GPG-KEY-elasticsearch
  sha512sum -c *.sha512
  ```
- **Without .txt files.** If your transfer accepts `.sh` files, upload `rhel-vms/elk-airgap/` from GitHub as it is, and run `sudo bash ~/elk-airgap/setup-bundle.sh`.

## Appendix C — Make the .txt bundle from GitHub

When the scripts change in git: on GitHub, **Code → Download ZIP**, extract it to Downloads, then in PowerShell:

```powershell
$src = "$HOME\Downloads\elasticsearch-main\rhel-vms\elk-airgap"
$out = "C:\elastic-transfer\elk-airgap"
Remove-Item $out -Recurse -Force -ErrorAction SilentlyContinue
Copy-Item $src $out -Recurse
Get-ChildItem $out -Recurse -Force -File -Filter '.*' | Remove-Item                 # .gitignore and similar
Get-ChildItem $out -Recurse -File -Include *.sh, *.md, *.conf | Rename-Item -NewName { $_.Name + ".txt" }
Copy-Item "$out\scripts\env.example.sh.txt" "$out\scripts\env.sh.txt"
Compress-Archive $out "C:\elastic-transfer\elk-airgap-bundle-txt.zip" -Force
```

## Sources

- [Elastic: Tutorial, self-managed install on several hosts](https://www.elastic.co/docs/deploy-manage/deploy/self-managed/tutorial-self-managed-install)
- [Elastic: Install Elasticsearch with RPM](https://www.elastic.co/docs/deploy-manage/deploy/self-managed/install-elasticsearch-with-rpm): security auto-configuration, enrollment, signing key fingerprint
- [Elastic: elasticsearch-reconfigure-node](https://www.elastic.co/docs/reference/elasticsearch/command-line-tools/reconfigure-node)
- [Elastic: Install Kibana with RPM](https://www.elastic.co/docs/deploy-manage/deploy/self-managed/install-kibana-with-rpm) and [Kibana settings](https://www.elastic.co/docs/reference/kibana/configuration-reference/general-settings)
- [Elastic: Secure settings (keystores)](https://www.elastic.co/docs/deploy-manage/security/secure-settings)
- [Elastic: Secure the Logstash connection to Elasticsearch](https://www.elastic.co/docs/reference/logstash/secure-connection) and [Logstash keystore](https://www.elastic.co/docs/reference/logstash/keystore)
- [Elastic: vm.max_map_count](https://www.elastic.co/docs/deploy-manage/deploy/self-managed/vm-max-map-count) and [Disable swapping](https://www.elastic.co/docs/deploy-manage/deploy/self-managed/setup-configuration-memory)
- [Elastic: Upgrade Elasticsearch (rolling upgrade)](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/elasticsearch)
- [Elastic: Cluster state encryption (9.5+)](https://www.elastic.co/docs/reference/elasticsearch/cluster-state-encryption-key)
- [Red Hat: SHA-1 package signatures distrusted in RHEL 9](https://www.redhat.com/en/blog/rhel-security-sha-1-package-signatures-distrusted-rhel-9)
