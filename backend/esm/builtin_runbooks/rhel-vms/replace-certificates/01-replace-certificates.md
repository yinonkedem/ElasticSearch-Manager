---
topic: Certificates
platform: vms
kind: runbook
order: 5
---

# Runbook: replace the Elasticsearch node certificates on RHEL VMs (same CA)

Replace `old_cert.p12` with `new_cert.p12` on every node, using one rolling restart. The CA is the same, so `trust.p12` does not change. PDF to carry into the air gap: [pdf/01-replace-certificates.pdf](pdf/01-replace-certificates.pdf).

**How to use this runbook**

- Run everything as root, in bash, on the node you are working on.
- Copy **one code block at a time**. Many commands ask for a password, and pasting two blocks together would put the next command into the password prompt.
- `curl` asks for the password of the `elastic` user. `openssl` and `keytool` ask for the password of the file being read.
- Paths assume a DEB or RPM install, with the certificate files directly in `/etc/elasticsearch`.

## Part A. Prepare every node (no downtime)

Do Part A on all nodes before you restart any of them.

### A1. Set the variables

> **Why:** The other commands use these short names, so you type the hostname and file path only here. The values exist only in the current terminal and change nothing in Elasticsearch.

| Variable | What to write | Example |
| --- | --- | --- |
| `NODE` | The full hostname of the server you are on now. It must be a name written inside the certificate (SAN). Do not write `localhost`, `https://` or a port. | `es-node1.company.local` |
| `PFX` | The full path of the new PFX file of **this** node, where you copied it on this server. | `/root/es-node1.pfx` |

To find the two values, run this:

```bash
hostname -f
ls -l /root/*.pfx
```

To see which names the current certificate accepts, run this:

```bash
echo | openssl s_client -connect $(hostname -f):9200 2>/dev/null > /tmp/cur.pem
openssl x509 -in /tmp/cur.pem -noout -ext subjectAltName
```

**Edit these two values**, then run the block. Do this on each node with its own values.

```bash
export NODE=node1.example.com
export PFX=/root/node1.pfx
```

Run this block as it is. Do not edit it.

```bash
export CT="Content-Type: application/json"
export ES=https://$NODE:9200
export W=/root/es-cert-change
export ESH=/usr/share/elasticsearch
mkdir -p -m 700 $W
```

If you open a new terminal later, run the last two A1 blocks again.

### A2. Check that trust.p12 contains the CA

> **Why:** `trust.p12` is the list of CAs this node trusts. It must contain the CA that signed the new certificates, otherwise the nodes will refuse to talk to each other. This step only reads the file.

Use the **truststore** password. A wrong or empty password gives an error, or a list with 0 entries.

```bash
$ESH/jdk/bin/keytool -list -v -keystore /etc/elasticsearch/trust.p12 | tee $W/trust.txt
```

```bash
grep -E 'Alias|Owner|Issuer|CA:' $W/trust.txt
```

**Expected:** at least one entry with `CA:true`. If you see only node names, stop: the CA must be added first.

If you do not know the truststore password, this prints it on the screen:

```bash
$ESH/bin/elasticsearch-keystore show xpack.security.transport.ssl.truststore.secure_password
```

### A3. Check the new certificate

> **Why:** This proves, before any restart, that the new certificate is trusted by `trust.p12` and can be used both as a server and as a client. Nodes need both, because they connect to each other in both directions.

Export the certificates. No private keys are written.

```bash
openssl pkcs12 -in /etc/elasticsearch/trust.p12 -nokeys -out $W/trust.pem
```

```bash
openssl pkcs12 -in $PFX -clcerts -nokeys -out $W/node.pem
```

```bash
openssl pkcs12 -in $PFX -nokeys -out $W/all.pem
```

```bash
cd $W
openssl verify -partial_chain -purpose sslserver -CAfile trust.pem -untrusted all.pem node.pem
openssl verify -partial_chain -purpose sslclient -CAfile trust.pem -untrusted all.pem node.pem
```

**Expected:** `node.pem: OK` twice. If either one fails, stop and do not restart any node. An "unsuitable certificate purpose" error means the CA team must reissue the certificate with both serverAuth and clientAuth.

```bash
openssl x509 -in $W/node.pem -noout -subject -issuer -enddate -ext subjectAltName
```

**Expected:** this node's own name, the new expiry date, and every hostname or IP that clients use to reach it.

### A4. Back up the configuration and copy the new certificate

> **Why:** The backup is what you use for a rollback. The new certificate is placed next to the old one, but Elasticsearch ignores it until the configuration is changed in step B4.

Run the backup once only, before any change.

```bash
cp -a /etc/elasticsearch /root/es-config-backup
chmod 700 /root/es-config-backup
```

```bash
cp $PFX /etc/elasticsearch/new_cert.p12
chown root:elasticsearch /etc/elasticsearch/new_cert.p12
chmod 640 /etc/elasticsearch/new_cert.p12
ls -l /etc/elasticsearch/*.p12
```

Do not overwrite or delete `old_cert.p12`. The running node still uses it.

## Part B. Restart one node at a time

> **Warning:** Finish B1 to B8 on one node before you start the next one. Do the elected master last. Indices without replicas are unavailable while their node is down.

### B1. Check that the cluster is green

> **Why:** Green means every shard has all its copies. Only then is it safe to take one node down, because the other nodes still hold a copy of its data.

```bash
curl --cacert $W/trust.pem -u elastic "$ES/_cluster/health?pretty"
```

```bash
curl --cacert $W/trust.pem -u elastic "$ES/_cat/master?v"
```

**Expected:** `"status" : "green"`. The second command shows which node is the master. If `curl` reports a hostname mismatch, set `NODE` to a name that is in the current certificate.

### B2. Limit shard allocation and flush

> **Why:** This stops the cluster from rebuilding the replicas of the stopped node on other nodes, which would cause heavy disk and network load for a short restart. The flush writes recent data to disk, so recovery is faster.

```bash
echo '{"persistent":{"cluster.routing.allocation.enable":"primaries"}}' > $W/off.json
echo '{"persistent":{"cluster.routing.allocation.enable":null}}' > $W/on.json
```

```bash
curl --cacert $W/trust.pem -u elastic -X PUT "$ES/_cluster/settings" -H "$CT" -d @$W/off.json
```

```bash
curl --cacert $W/trust.pem -u elastic -X POST "$ES/_flush"
```

**Expected:** `"acknowledged":true`, then a flush result with `"failed":0`.

### B3. Stop the node

> **Why:** Elasticsearch reads its configuration and passwords only when it starts, so the node must be restarted to use them. The other nodes keep serving requests.

```bash
systemctl stop elasticsearch
```

### B4. Point the configuration to the new certificate

> **Why:** This tells Elasticsearch to use the new file for HTTP (clients, port 9200) and for transport (between nodes, port 9300).

This changes only the two keystore lines.

```bash
sed -i '/ssl.keystore.path/s/old_cert.p12/new_cert.p12/' /etc/elasticsearch/elasticsearch.yml
grep -E 'ssl.(keystore|truststore).path' /etc/elasticsearch/elasticsearch.yml
```

**Expected** (compare only, do not paste):

```yaml
xpack.security.http.ssl.keystore.path: new_cert.p12
xpack.security.http.ssl.truststore.path: trust.p12
xpack.security.transport.ssl.keystore.path: new_cert.p12
xpack.security.transport.ssl.truststore.path: trust.p12
```

### B5. Store the password of the new PFX

> **Why:** A PFX file is protected by a password. Elasticsearch keeps that password in its own encrypted keystore, and needs it to open the new file when it starts.

Skip this step if the new PFX has the same password as `old_cert.p12`. Answer `y` when asked to overwrite. Do not change the truststore passwords.

```bash
$ESH/bin/elasticsearch-keystore add xpack.security.http.ssl.keystore.secure_password
```

```bash
$ESH/bin/elasticsearch-keystore add xpack.security.transport.ssl.keystore.secure_password
```

### B6. Start the node

> **Why:** The node loads the new certificate and joins the cluster again. The nodes that still use the old certificate accept it, because both certificates come from the same CA.

```bash
systemctl start elasticsearch
```

```bash
curl --cacert $W/trust.pem -u elastic "$ES/_cat/nodes?v"
```

**Expected:** all nodes are listed, including this one. It can take a minute or two. If the node does not come back, go to Part D.

### B7. Check that the new certificate is in use

> **Why:** This asks the running node which certificate it presents on each port, and compares it with the new file.

```bash
for p in 9200 9300; do
echo | openssl s_client -connect $NODE:$p 2>/dev/null | openssl x509 -noout -serial -enddate
done
openssl x509 -in $W/node.pem -noout -serial -enddate
```

**Expected:** the same serial number and expiry date three times.

### B8. Re-enable allocation and wait for green

> **Why:** This cancels step B2, so the replicas on this node become active again. If you skip the wait and stop the next node too early, some data can become unavailable.

```bash
curl --cacert $W/trust.pem -u elastic -X PUT "$ES/_cluster/settings" -H "$CT" -d @$W/on.json
```

```bash
curl --cacert $W/trust.pem -u elastic "$ES/_cluster/health?wait_for_status=green&timeout=300s"
```

**Expected:** `"status":"green"` and `"timed_out":false`. If it timed out, run the second command again. Then continue with B1 on the next node.

## Part C. After all nodes are done

### C1. Check for errors and test the clients

> **Why:** This finds nodes or clients that fail to connect with the new certificate, while you can still roll back easily.

Run this on every node.

```bash
journalctl -u elasticsearch --since today | grep -iE 'SSLHandshake|PKIX'
grep -iE 'SSLHandshake|PKIX' /var/log/elasticsearch/*.log
```

**Expected:** no new errors since the last restart. Also check that Kibana, Logstash, Beats and your applications still connect. Only clients that use the old node certificate itself, or its fingerprint, need a change.

### C2. Get the old serial numbers for the security team

> **Why:** The serial number identifies each certificate exactly, so the security team revokes only the old ones.

Run this on every node.

```bash
openssl pkcs12 -in /etc/elasticsearch/old_cert.p12 -clcerts -nokeys -out $W/old.pem
```

```bash
openssl x509 -in $W/old.pem -noout -subject -serial
```

Wait a few days, then send them the serial numbers with this message:

> Please revoke only the old Elasticsearch node certificates listed here. All nodes have been switched to the new ones. The issuing CA (root and intermediate) must stay active, because the new certificates depend on it.

### C3. Clean up

> **Warning:** Delete only the old certificate, the temporary files and the extra copy in `/root`. **Never delete `new_cert.p12` or `trust.p12` from `/etc/elasticsearch`.** Elasticsearch reads them at every start, and without them the node will not start.

Do this on every node, only when everything works and you no longer need a rollback. Keep one copy of the new PFX and its password in a secure place, such as your password vault.

```bash
grep -n old_cert /etc/elasticsearch/elasticsearch.yml
```

**Expected:** no output. If you see a line, stop: this node still uses the old certificate.

`$PFX` is the extra copy in `/root` that you set in A1.

```bash
rm -f /etc/elasticsearch/old_cert.p12
rm -rf /root/es-cert-change /root/es-config-backup
rm -f $PFX
```

```bash
ls -l /etc/elasticsearch/new_cert.p12 /etc/elasticsearch/trust.p12
```

**Expected:** both files are still there.

## Part D. Rollback (one node)

Use this if a node does not start or does not rejoin. Do not continue to other nodes until it is fixed.

See the reason first. "keystore password was incorrect" means step B5 needs to be repeated.

```bash
journalctl -u elasticsearch -n 50 --no-pager
```

Restore the old configuration:

```bash
systemctl stop elasticsearch
cp -a /root/es-config-backup/elasticsearch.yml /etc/elasticsearch/
cp -a /root/es-config-backup/elasticsearch.keystore /etc/elasticsearch/
systemctl start elasticsearch
```

Then run B8 to re-enable allocation. The other nodes accept the old certificate because it comes from the same CA.
