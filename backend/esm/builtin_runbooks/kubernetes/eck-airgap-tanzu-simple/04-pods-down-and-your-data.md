---
topic: Pods down
platform: kubernetes
kind: explainer
order: 4
---

# When Elasticsearch pods go down: what happens to the data, and what to do

Written 2026-12-02, for the cluster built with [01-deploy.md](01-deploy.md) (`es-prod` in namespace `elastic`).

**Short answer:** the data is not gone. Pods are disposable; the data lives on the persistent volumes, which outlive pods, image problems, node restarts and even the operator. You lose data only if the volumes themselves are deleted or the storage underneath fails.

## How the pieces fit

| Layer | In this cluster | If it disappears |
| --- | --- | --- |
| `Elasticsearch` object | `es-prod` | ECK stops managing it. With `volumeClaimDeletePolicy: DeleteOnScaledownOnly` (set in 01), the PVCs stay even if this object is deleted |
| ECK operator | `elastic-operator-0` | Nothing happens to data. Running pods keep running; nobody repairs them until the operator is back |
| StatefulSet → Pods | `es-prod-es-default-0/1/2` | Recreated with the **same name**, and each re-attaches its own PVC |
| PVC → PV → disk | `elasticsearch-data-es-prod-es-default-0/1/2` → vSphere CNS disk | **This is the data.** It survives everything above |

A returning pod `es-prod-es-default-1` always gets PVC `elasticsearch-data-es-prod-es-default-1` back. Elasticsearch finds its indices and cluster state on that disk and rejoins as if it had restarted.

## Scenarios

- **Image blocked** (Harbor down, image deleted, `regcred` password changed): pods that are already running keep running. A pod that restarts on the same node usually starts fine too, because the image is cached there. Only a pod that lands on a new node gets stuck in `ImagePullBackOff`. The data waits on its PVC; once Harbor is fixed, the pod starts with it.
- **One pod down:** the cluster turns yellow and keeps working. Every shard has a copy on another node (the default of 1 replica), and 2 of 3 master-eligible nodes are still enough to elect a master.
- **All three pods down:** the cluster is unavailable, but all three disks are intact. When the pods return, the cluster forms again from what is on disk. Nothing has to be restored.
- **A Tanzu worker node dies:** its pod cannot move to another node, because the anti-affinity rule allows one Elasticsearch pod per node. It stays `Pending` until the node returns or Tanzu replaces it. The vSphere disk must first detach from the dead node; Kubernetes waits about 6 minutes before forcing that, so a `Multi-Attach` event in the meantime is normal.

## When data really is lost

1. **The PVCs are deleted.** That happens with `kubectl delete pvc`, by deleting the namespace, or by deleting the `Elasticsearch` object if the volume claim policy is left at ECK's default. With the usual StorageClass setting (`reclaimPolicy: Delete`), deleting a PVC also deletes the vSphere disk.
2. **The storage fails.** One disk lost is survivable because replicas live on other nodes. Two or more lost means some shards are gone, and only a snapshot brings them back.

PVCs are not a backup. They survive pod failures, but a mistaken delete or a datastore failure takes them with it.

## What to do when pods go down suddenly

**Do not** delete PVCs, the namespace or the `Elasticsearch` object, and do not "reinstall to fix it". Those are the only actions here that actually destroy data. Instead:

```bash
kubectl -n elastic get elasticsearch,pods,pvc          # what is down; PVCs must still say Bound
kubectl -n elastic describe pod es-prod-es-default-1   # Events at the bottom say why
kubectl -n elastic logs es-prod-es-default-1 -c elasticsearch --previous --tail=50
kubectl -n elastic-system logs sts/elastic-operator --tail=50
```

| Pod status | Usual cause | Fix |
| --- | --- | --- |
| `ImagePullBackOff` | Harbor unreachable, image missing, `regcred` wrong | Fix Harbor or the secret; the pod starts by itself |
| `Pending` | Node down or full, or the disk still attached to a dead node | Wait for the node, or Tanzu's replacement; free capacity |
| `CrashLoopBackOff` | Disk full, a bad config change, memory | Read the logs; fix the cause; grow the disk if it is full |
| `OOMKilled` | Not enough memory | Raise memory in `elasticsearch.yaml` and apply |

Once the cause is fixed, ECK brings the pods back on their own disks. Watch the health go from red to yellow to green as shards recover.

## Three protections worth having

1. **Protect the disks from deletion.** Check the `RECLAIM POLICY` column in `kubectl get pv`. If it says `Delete`, switch the three Elasticsearch volumes to `Retain`:
   ```bash
   for pv in $(kubectl get pvc -n elastic -o jsonpath='{.items[*].spec.volumeName}'); do
     kubectl patch pv $pv -p '{"spec":{"persistentVolumeReclaimPolicy":"Retain"}}'
   done
   ```
2. **Take snapshots to storage outside the cluster** (NFS, or S3-compatible such as MinIO), with a daily snapshot policy (SLM). This is the only real protection against a lost datastore or a mistaken delete. Step 1 of [03-upgrade.md](03-upgrade.md) sets this up.
3. **Protect the images in Harbor.** Make sure no Harbor retention rule can delete `elasticsearch`, `kibana` or `eck-operator` tags in use; an immutable-tag rule on the project prevents it.
