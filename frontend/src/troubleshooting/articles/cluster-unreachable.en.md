---
title: ES Manager cannot reach a cluster
summary: The cluster shows unreachable, credentials rejected or a collection error: find whether the cluster, the network or the account is the problem.
category: portal
order: 10
---
## First: is the cluster itself down?

ES Manager tries every address listed for the cluster, one after the other: one node down does not stop it. When none answers, check the servers: see [A node's service stopped](/troubleshooting/node-down).

From Kibana, or from a server of the cluster:

```bash
curl -sk -u elastic https://localhost:9200/_cluster/health?pretty
```

## Then: what ES Manager says

Open **Admin → Clusters → Edit → Test connection**. It names the problem:

| What it says | What to do |
|---|---|
| Unreachable, or timed out | The network between the portal's pods and port 9200 of the nodes (firewall, DNS). The node addresses may have changed |
| A certificate error | The CA in the cluster's settings is not the one that signed the nodes' certificates (were they replaced?). For an older internal CA, try **Relaxed** |
| 401, credentials rejected | The `esm-monitor` password was changed or the user removed: set the password again in the cluster's settings |
| Not allowed (403) on some features | The `esm_monitor` role lacks a privilege: the cluster's Overview lists which |

When a node certificate is about to expire, or has been replaced:

```bash
openssl s_client -connect es-node1.example.local:9200 </dev/null 2>/dev/null | openssl x509 -noout -subject -enddate
```

## See exactly what one collection does

```bash
kubectl -n esm exec deploy/esm-worker -- esm collect-once --cluster <the cluster's short name>
```
