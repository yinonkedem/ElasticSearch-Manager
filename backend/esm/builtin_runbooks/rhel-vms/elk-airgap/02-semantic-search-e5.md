---
topic: Semantic search
platform: vms
kind: runbook
order: 2
---

# Runbook: E5 semantic search on the RHEL VMs (air-gapped)

Written 2026-12-14. For version 9.3.3 and the cluster from [01-deploy.md](01-deploy.md). The Kubernetes version is [02-semantic-search-e5-nomic.md](../../kubernetes/eck-airgap-tanzu-simple/02-semantic-search-e5-nomic.md).

## How this works (read once)

- E5 (`multilingual-e5-small`) turns text into vectors, so a search finds documents by meaning, in many languages. It runs inside Elasticsearch, on the nodes' CPUs. There is nothing else to install.
- Elasticsearch normally downloads E5 from the internet. Here you copy its 3 files into `/etc/elasticsearch/models` on the 3 Elasticsearch nodes, and one cluster setting tells Elasticsearch to read them from there. The folder must be inside Elasticsearch's config folder, which on these servers is `/etc/elasticsearch`. No HTTP server and no restart are needed.
- Elasticsearch copies the model into the cluster once (Part 4). After that, searching does not use the files on disk. Keep them for a re-install.
- **License:** E5 needs a Platinum or Enterprise license, or the 30-day trial. Check in Kibana: **Stack Management → License Management**. On Basic, Part 4 fails with a license error.
- Parts 3 to 5 run in **Kibana → Dev Tools**, logged in as `elastic`. Run each request on its own: put the cursor in it and click ▶.

| Where | What goes there |
| --- | --- |
| es-node1, es-node2, es-node3 | The 3 E5 files, in `/etc/elasticsearch/models` |
| Kibana → Dev Tools | One cluster setting, the model, the `e5` endpoint, your indexes |
| kibana1, logstash1 | Nothing |

## Part 1 — Download the 3 files (on Windows, internet side)

In PowerShell. Type `curl.exe`, not `curl`: in Windows PowerShell, `curl` is a different command.

```powershell
$m   = "multilingual-e5-small_linux-x86_64"     # the version made for Linux on Intel/AMD, like these servers
$dir = "C:\elastic-transfer\ml-models"
New-Item -ItemType Directory -Force $dir | Out-Null
Set-Location $dir
foreach ($ext in "metadata.json", "pt", "vocab.json") {
  curl.exe -fLO "https://ml-models.elastic.co/$m.$ext"
}
Get-FileHash -Algorithm SHA256 "$m.*" | Format-Table Hash, Path -AutoSize
```

Keep the 3 hash values in Notepad: 2.2 compares them. Carry the 3 files into the air gap. If your transfer accepts only `.txt` files, add `.txt` to the names: 2.2 takes it off.

Keep the names exactly as downloaded. If you already have the generic version (names without `_linux-x86_64`), it works too: use the model ID `.multilingual-e5-small` in Part 4.

On Linux instead of Windows:

```bash
m=multilingual-e5-small_linux-x86_64
for ext in metadata.json pt vocab.json; do curl -fLO https://ml-models.elastic.co/$m.$ext; done
sha256sum $m.*
```

## Part 2 — Put the files on the 3 Elasticsearch nodes (MobaXterm)

### 2.1 Upload

Drag the 3 files into the home folder of **es-node1, es-node2 and es-node3** (the Sftp panel on the left). kibana1 and logstash1 don't need them.

### 2.2 es-node1, es-node2, es-node3 — move them into place

MultiExec must reach only the 3 Elasticsearch tabs here: close the kibana1 and logstash1 tabs first, or type the commands in each of the 3 tabs. Become root first if you are not (`sudo -i`), then:

```bash
H=$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)          # the home folder you uploaded to
for f in "$H"/multilingual-e5-small*.txt; do [ -f "$f" ] && mv "$f" "${f%.txt}"; done   # takes off a .txt
sha256sum "$H"/multilingual-e5-small*
```

Every value must match the one from Part 1. A different value means the file changed on the way: upload it again. The `.pt` file is binary, and a transfer that treats it as text breaks it.

```bash
mkdir -p /etc/elasticsearch/models
mv "$H"/multilingual-e5-small* /etc/elasticsearch/models/
chown -R root:elasticsearch /etc/elasticsearch/models
chmod 750 /etc/elasticsearch/models && chmod 640 /etc/elasticsearch/models/*
restorecon -R /etc/elasticsearch/models          # SELinux labels: the files came from a home folder
ls -l /etc/elasticsearch/models
```

You should see the 3 files, owned by `root elasticsearch`, with `-rw-r-----`.

## Part 3 — Point Elasticsearch at the folder (Kibana → Dev Tools)

```
PUT _cluster/settings
{
  "persistent": {
    "xpack.ml.model_repository": "file:///etc/elasticsearch/models/"
  }
}
```

You should see `"acknowledged" : true`. The setting applies to all nodes at once and stays after restarts.

Elastic's E5 page puts the same setting in `elasticsearch.yml` instead, which needs a rolling restart. If you already did that, with `file:///etc/elasticsearch/models/`, skip this part: both ways work.

## Part 4 — Load the model and create the `e5` endpoint (Dev Tools)

Do it in order: first copy the model into the cluster and wait until the copy is complete, then create the endpoint, which starts the model. A model started before its copy is complete fails with "Model definition truncated".

With the generic files, use `.multilingual-e5-small` everywhere below instead of `.multilingual-e5-small_linux-x86_64`.

### 4.1 Copy the model into the cluster

```
PUT _ml/trained_models/.multilingual-e5-small_linux-x86_64
{
  "input": { "field_names": ["text_field"] }
}
```

It answers at once. The copy continues in the background.

### 4.2 Wait until the copy is complete

```
GET _ml/trained_models/.multilingual-e5-small_linux-x86_64?include=definition_status&filter_path=trained_model_configs.fully_defined
```

Run it again every few seconds until it says `"fully_defined" : true`. Go on only then.

### 4.3 Create the endpoint

```
PUT _inference/text_embedding/e5?timeout=10m
{
  "service": "elasticsearch",
  "service_settings": {
    "model_id": ".multilingual-e5-small_linux-x86_64",
    "num_allocations": 1,
    "num_threads": 1
  }
}
```

It starts the model on one of the nodes and answers with the endpoint's settings. Part 5 uses the endpoint by its name, `e5`.

### 4.4 Check

```
GET _ml/trained_models/.multilingual-e5-small_linux-x86_64/_stats?filter_path=trained_model_stats.deployment_stats.state

POST _inference/text_embedding/e5
{
  "input": "hello world"
}
```

The first should say `"state" : "started"`. The second returns a list of 384 numbers. The model also shows in Kibana under **Machine Learning → Trained Models**.

The model runs on one node. When that node stops, for example during a restart or an upgrade, Elasticsearch starts the model on another node. For that minute, indexing into E5 fields and semantic searches can fail: try again when 4.4 says `started`.

## Part 5 — Use it for semantic search (Dev Tools)

A `semantic_text` field does all the work: Elasticsearch turns each document into vectors with `e5` when you index it, and turns the query into a vector when you search. No ingest pipeline is needed.

```
PUT docs-e5
{
  "mappings": {
    "properties": {
      "content": { "type": "semantic_text", "inference_id": "e5" }
    }
  }
}

POST docs-e5/_doc?refresh
{
  "content": "Elasticsearch runs on three RHEL servers in the data center"
}

GET docs-e5/_search
{
  "query": {
    "semantic": { "field": "content", "query": "where is the search cluster installed?" }
  }
}
```

The search finds the document although the query uses other words. E5 is multilingual, so a question in Hebrew finds English text too.

For your own data, give every field you want to search by meaning `"type": "semantic_text", "inference_id": "e5"`. The vectors in such an index only make sense with E5: to move an index to another model, re-index it into a new index.

**Later:**

- **Upgrades:** the stored model and the `e5` endpoint stay in the cluster. After the last node of an upgrade (01-deploy.md, "Upgrade to a new version later"), run the checks of 4.4.
- **Remove E5:** the two `DELETE` requests below, then the indexes that use it.

## Troubleshooting

The logs are the same as in [01-deploy.md](01-deploy.md#troubleshooting). Model errors are in the log of the elected master: `./check.sh cluster` shows which node it is.

| What you see | Why | What to do |
| --- | --- | --- |
| Part 3 is refused, and the error mentions the config directory | The folder is not inside `/etc/elasticsearch` | Use exactly `file:///etc/elasticsearch/models/` |
| 4.1: an error about the license | Basic license | **Stack Management → License Management**: upload a Platinum or Enterprise license file, or start the trial |
| 4.1: "not found", or an error reading a file | A node lacks the files, a name is wrong (a `.txt` left, or ` (1)` added by Windows), or the setting is missing | `ls -l /etc/elasticsearch/models` on all 3 nodes. In Dev Tools: `GET _cluster/settings?filter_path=**.model_repository` |
| 4.1: access denied | Elasticsearch cannot read the files | The `chown` and `chmod` lines of 2.2 again, on all 3 nodes |
| 4.2 stays `false` for minutes | The copy stopped | The log of the elected master: `grep -i model /var/log/elasticsearch/<CLUSTER_NAME>.log \| tail -n 20` |
| 4.3: the endpoint already exists | An earlier attempt created it | `DELETE _inference/text_embedding/e5`, then 4.3 again |
| The state stays `starting`, or an error about memory | The nodes have too little memory for machine learning | Give the VMs more RAM (01-deploy.md suggests 16 GB). `GET _ml/memory/_stats?human` shows what each node has |
| An error that mentions the platform or the CPU | The optimized version does not run on these CPUs | Use the generic files (`multilingual-e5-small.*`) and the model ID `.multilingual-e5-small` |
| "Model definition truncated" | The model was started before its copy was complete, or a file arrived damaged | Delete both (below), compare the hashes (2.2), then 4.1, wait for `true` in 4.2, then 4.3 |
| A search says the inference endpoint is not found | The endpoint has another name | `GET _inference/_all` |

Delete a failed attempt before you try again (a "not found" answer is fine):

```
DELETE _inference/text_embedding/e5?force=true

DELETE _ml/trained_models/.multilingual-e5-small_linux-x86_64?force=true
```

## Sources

- [Elastic: E5, including the air-gapped install and the file names](https://www.elastic.co/docs/explore-analyze/machine-learning/nlp/ml-nlp-e5)
- [Elastic: Machine learning settings (`xpack.ml.model_repository`)](https://www.elastic.co/docs/reference/elasticsearch/configuration-reference/machine-learning-settings)
- [Elastic: Create an Elasticsearch inference endpoint](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-inference-put-elasticsearch)
- [Elastic: The `semantic_text` field type](https://www.elastic.co/docs/reference/elasticsearch/mapping-reference/semantic-text)
