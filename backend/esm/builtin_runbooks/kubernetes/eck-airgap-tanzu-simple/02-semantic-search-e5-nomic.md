---
topic: Semantic search
platform: kubernetes
kind: runbook
order: 2
---

# Quick runbook: E5 and nomic semantic search in air-gapped Elasticsearch

Written 2026-11-30, updated 2026-12-01. Living version: [Claude doc](https://claude.ai/artifact/NxcgZLmUcFC5fj1j8ouVWB). The two Python helpers it uses are in [`scripts/`](scripts/): [`serve-models.py`](scripts/serve-models.py) and [`nomic-proxy.py`](scripts/nomic-proxy.py).

## Before you start

After Steps 1–5, the E5 model (`multilingual-e5-small`) runs inside your Elasticsearch cluster, and an index can do semantic search with it. Elasticsearch normally downloads E5 from the internet; here a temporary HTTP server on your Linux server hands it the files instead. Steps 6–9 connect the nomic model as a second option.

**Set these variables once** in the shell on the Linux server that has `kubectl`. The values shown are fake.

```bash
export ES_NS=elastic                          # namespace of the cluster
export CLUSTER=es-prod                        # name of the cluster
export MODELS_DIR=/data/ml-models             # folder for the E5 files on the Linux server
export MODELS_HOST=10.0.0.20                  # IP of the Linux server, as the pods see it
export ES_IP=$(kubectl -n ${ES_NS} get svc ${CLUSTER}-es-http -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
export ELASTIC_PW=$(kubectl -n ${ES_NS} get secret ${CLUSTER}-es-elastic-user -o go-template='{{.data.elastic | base64decode}}')
```

**You need:**

- A machine with internet access, for Step 1 only.
- `python3` on the Linux server, and pods able to reach it on TCP 8080.
- The `elasticsearch.yaml` you applied when you deployed the cluster.
- A rolling restart in Step 3, one pod at a time. The cluster stays up during it.

## Step 1 — Download the E5 files (machine with internet access)

Download two versions, three files each: the generic one, and the one optimized for Linux on Intel/AMD (`_linux-x86_64`), which your Tanzu nodes will use.

```bash
mkdir ml-models && cd ml-models
for m in multilingual-e5-small multilingual-e5-small_linux-x86_64; do
  for ext in metadata.json pt vocab.json; do
    curl -fLO "https://ml-models.elastic.co/$m.$ext"
  done
done
ls -lh          # 6 files
sha256sum *     # note the values: Step 2.3 compares them
```

Carry the `ml-models` folder into the air gap, to `${MODELS_DIR}` on the Linux server.

## Step 2 — Serve the files over HTTP (Linux server)

The server only needs to run until Step 4 finishes; Elasticsearch keeps its own copy of the model after that. It must not ask for a password, because the Elasticsearch model downloader cannot log in.

Use [`scripts/serve-models.py`](scripts/serve-models.py), not `python3 -m http.server`. If Elasticsearch asks for a file in parts, the built-in Python server ignores that and sends the whole file every time, and the model can end up stored incomplete ("Model definition truncated"). This one answers each part correctly and needs only Python.

**2.1 Copy it** to `/data/serve-models.py` on the Linux server.

**2.2 Start it** in a second terminal and leave it running until the end of Step 4:

```bash
python3 /data/serve-models.py 8080 ${MODELS_DIR}
# if a host firewall blocks the port (firewalld): sudo firewall-cmd --add-port=8080/tcp
```

**2.3 Check** from an Elasticsearch pod, in the first terminal:

```bash
F=http://${MODELS_HOST}:8080/multilingual-e5-small_linux-x86_64.pt
kubectl -n ${ES_NS} exec ${CLUSTER}-es-default-0 -c elasticsearch -- curl -sI $F | head -1          # HTTP/1.0 200 OK
kubectl -n ${ES_NS} exec ${CLUSTER}-es-default-0 -c elasticsearch -- \
  curl -s -o /dev/null -w '%{http_code}\n' -H 'Range: bytes=0-99' $F                             # 206
```

Also check that the files arrived whole: `sha256sum ${MODELS_DIR}/*` must print the same values as on the machine where you downloaded them.

## Step 3 — Point Elasticsearch at the files

One new setting, `xpack.ml.model_repository`, goes under `config:` in `elasticsearch.yaml`. The command below adds it right after the GeoIP line:

```bash
cp elasticsearch.yaml elasticsearch.yaml.bak
sed -i "/ingest.geoip.downloader.enabled: false/a\      xpack.ml.model_repository: http://${MODELS_HOST}:8080" elasticsearch.yaml
grep -n -A1 geoip elasticsearch.yaml        # the new line must sit directly under it, same indent
```

The result looks like this:

```yaml
    config:
      ingest.geoip.downloader.enabled: false
      xpack.ml.model_repository: http://10.0.0.20:8080
      xpack.security.authc.realms.active_directory.ad1:
```

Apply it. ECK restarts the 3 pods one at a time and waits for green between them.

```bash
kubectl apply -f elasticsearch.yaml
kubectl -n ${ES_NS} get elasticsearch -w       # wait for PHASE Ready and HEALTH green; Ctrl+C

# every pod has the setting
for i in 0 1 2; do
  kubectl -n ${ES_NS} exec ${CLUSTER}-es-default-$i -c elasticsearch -- \
    grep model_repository /usr/share/elasticsearch/config/elasticsearch.yml
done
```

## Step 4 — Create the E5 endpoint

Do it in two parts: first download the model and wait until it is stored completely, then create the endpoint, which starts it. Starting a model before its download has finished is what causes "Model definition truncated".

**4.1 Download the model and wait.** This can take several minutes; the server's terminal shows the requests.

```bash
curl -s -u "elastic:$ELASTIC_PW" -X PUT \
  "http://${ES_IP}:9200/_ml/trained_models/.multilingual-e5-small_linux-x86_64?wait_for_completion=true" \
  -H 'Content-Type: application/json' -d '{ "input": { "field_names": ["text_field"] } }'
```

**4.2 Check it is complete.** Go on only when this says `true`; if it says `false`, wait and check again.

```bash
curl -s -u "elastic:$ELASTIC_PW" \
  "http://${ES_IP}:9200/_ml/trained_models/.multilingual-e5-small_linux-x86_64?include=definition_status&pretty" | grep fully_defined
# expect: "fully_defined" : true
```

**4.3 Create the endpoint.** It finds the stored model and starts it. The endpoint is named `e5`; Step 5 refers to it by that name.

```bash
curl -s -u "elastic:$ELASTIC_PW" -X PUT "http://${ES_IP}:9200/_inference/text_embedding/e5?timeout=10m" \
  -H 'Content-Type: application/json' -d '{
  "service": "elasticsearch",
  "service_settings": {
    "model_id": ".multilingual-e5-small_linux-x86_64",
    "num_allocations": 1,
    "num_threads": 1
  }
}'
```

**4.4 Check it runs**

```bash
# deployment state: "started"
curl -s -u "elastic:$ELASTIC_PW" \
  "http://${ES_IP}:9200/_ml/trained_models/.multilingual-e5-small_linux-x86_64/_stats?pretty" | grep '"state"'

# a test embedding: returns a list of numbers
curl -s -u "elastic:$ELASTIC_PW" -X POST "http://${ES_IP}:9200/_inference/text_embedding/e5" \
  -H 'Content-Type: application/json' -d '{ "input": "hello world" }' | head -c 300; echo
```

When the state is `started`, stop the server with Ctrl+C. You can also see the model in Kibana under **Machine Learning → Trained Models**.

## Step 5 — Use it for semantic search

A `semantic_text` field does all the work: Elasticsearch turns each document into vectors with `e5` when you index it, and turns the query into a vector when you search. No ingest pipeline is needed.

```bash
# 1. An index whose "content" field uses E5
curl -s -u "elastic:$ELASTIC_PW" -X PUT "http://${ES_IP}:9200/docs-e5" -H 'Content-Type: application/json' -d '{
  "mappings": { "properties": { "content": { "type": "semantic_text", "inference_id": "e5" } } }
}'

# 2. Add a document
curl -s -u "elastic:$ELASTIC_PW" -X POST "http://${ES_IP}:9200/docs-e5/_doc?refresh" -H 'Content-Type: application/json' \
  -d '{ "content": "ECK runs Elasticsearch on Kubernetes" }'

# 3. Search by meaning: the query uses different words than the document
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/docs-e5/_search?pretty" -H 'Content-Type: application/json' \
  -d '{ "query": { "semantic": { "field": "content", "query": "how do I run search on k8s?" } } }'
```

The search returns the document with a score. E5 is multilingual, so a query in Hebrew finds English text too. For your own data, use `semantic_text` with `"inference_id": "e5"` on every field you want to search by meaning.

## Nomic: three ways to connect it

You have only nomic's URL, not its server, so you cannot copy files from it. Nomic also cannot run inside Elasticsearch the way E5 does: Elasticsearch only imports certain model architectures, and nomic's is not one of them. Elasticsearch therefore calls nomic over HTTP through an inference endpoint, and Step 6 tells you which of three ways gets it there:

- **Way A: direct.** The new cluster can reach the URL. Step 9 only.
- **Way B: relay.** Only your Linux computer can reach the URL. A small Python relay on it passes the cluster's requests to nomic and back. Steps 7 and 9.
- **Way C: fresh copy.** Nothing in your environment can reach the URL. nomic-embed-text is a public model, so you download it on a machine with internet access and run it on your Linux computer. Steps 8 and 9.

In Ways A and B, your documents' text travels to the other environment to be turned into vectors; check that this is allowed. In every way, the nomic server must stay up: Elasticsearch calls it every time it indexes into a nomic index and every time someone searches one.

## Step 6 — Test the URL from the cluster and from your Linux computer

```bash
export NOMIC_REMOTE=http://nomic.other-env.example:11434   # the URL you have, without /v1/embeddings (fake)
export NOMIC_MODEL=nomic-embed-text                         # model name on that server

# 1. From the cluster
kubectl -n ${ES_NS} exec ${CLUSTER}-es-default-0 -c elasticsearch -- \
  curl -s -m 5 ${NOMIC_REMOTE}/v1/embeddings -H 'Content-Type: application/json' \
  -d "{\"model\":\"${NOMIC_MODEL}\",\"input\":\"hello\"}" | head -c 200; echo

# 2. From your Linux computer
curl -s -m 5 ${NOMIC_REMOTE}/v1/embeddings -H 'Content-Type: application/json' \
  -d "{\"model\":\"${NOMIC_MODEL}\",\"input\":\"hello\"}" | head -c 200; echo
```

An answer that starts with `{"object":"list","data":[{"object":"embedding"` means it works. Nothing, a timeout or "connection refused" means no path.

| From the cluster | From your Linux computer | Way | Next |
| --- | --- | --- | --- |
| Works | (not needed) | A | `export NOMIC_URL=${NOMIC_REMOTE}`, then Step 9 |
| No path | Works | B | Step 7 |
| No path | No path | C | Step 8 |

If the answer says the model is not found, the server uses another name. List its names with `curl -s ${NOMIC_REMOTE}/v1/models` (Ollama also answers `/api/tags`), set `NOMIC_MODEL` to the right one and test again. If the server asks for an API key, add `-H "Authorization: Bearer <key>"` to the test and use that key in Step 9.

## Step 7 — Way B: relay through your Linux computer

The relay, [`scripts/nomic-proxy.py`](scripts/nomic-proxy.py), is one Python file that needs no extra packages. The cluster calls your Linux computer on port 11434; the relay forwards each request, including any API key, to `${NOMIC_REMOTE}` and returns the answer. If nomic is down, the cluster gets a clear "nomic not reachable" error.

**7.1 Copy the relay** to `/opt/nomic-proxy/nomic-proxy.py` (`sudo mkdir -p /opt/nomic-proxy` first).

**7.2 Try it.** Start it in one terminal:

```bash
python3 /opt/nomic-proxy/nomic-proxy.py 11434 ${NOMIC_REMOTE}   # prints: Relaying 0.0.0.0:11434 -> ...
```

In a second terminal (with the same variables set), call it from the cluster:

```bash
export NOMIC_URL=http://${MODELS_HOST}:11434
kubectl -n ${ES_NS} exec ${CLUSTER}-es-default-0 -c elasticsearch -- \
  curl -s -m 10 ${NOMIC_URL}/v1/embeddings -H 'Content-Type: application/json' \
  -d "{\"model\":\"${NOMIC_MODEL}\",\"input\":\"hello\"}" | head -c 200; echo
```

If the answer starts with `{"object":"list"`, stop the relay with Ctrl+C. If a host firewall blocks the port, open it: `sudo firewall-cmd --permanent --add-port=11434/tcp && sudo firewall-cmd --reload`.

**7.3 Run it permanently** as a system service that starts on boot and restarts if it stops. The unit is also in [`manifests/nomic-proxy.service`](manifests/nomic-proxy.service).

```bash
sudo tee /etc/systemd/system/nomic-proxy.service >/dev/null <<EOF
[Unit]
Description=Relay from the Elasticsearch cluster to nomic
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=/usr/bin/python3 /opt/nomic-proxy/nomic-proxy.py 11434 ${NOMIC_REMOTE}
User=nobody
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now nomic-proxy
systemctl status nomic-proxy --no-pager       # active (running)
```

Then go to Step 9 with `NOMIC_URL=http://${MODELS_HOST}:11434`.

## Step 8 — Way C: fresh copy on your Linux computer

nomic-embed-text is public, so you can download the same model on a machine with internet access and run it with Ollama on your Linux computer. The model stays a plain folder on your disk; Docker only runs the Ollama program.

**8.1 On a machine with internet access and Docker.** Use a fixed Ollama version number instead of `latest`, so you know what you carried in.

```bash
export OLLAMA_VERSION=0.x.y                     # pick a current release number
mkdir nomic && cd nomic
docker pull ollama/ollama:${OLLAMA_VERSION}
docker run -d --name ollama-dl -v "$PWD/ollama:/root/.ollama" ollama/ollama:${OLLAMA_VERSION}
docker exec ollama-dl ollama pull nomic-embed-text
docker rm -f ollama-dl
docker save -o ollama.tar ollama/ollama:${OLLAMA_VERSION}
sudo tar czf nomic-ollama.tgz -C ollama models      # sudo: the files belong to root
```

Carry `ollama.tar` and `nomic-ollama.tgz` into the air gap, to `/data/nomic` on your Linux computer.

**8.2 On your Linux computer**

```bash
export OLLAMA_VERSION=0.x.y                     # same number as in 8.1
mkdir -p /data/nomic/ollama && tar xzf /data/nomic/nomic-ollama.tgz -C /data/nomic/ollama
docker load -i /data/nomic/ollama.tar
docker run -d --name nomic --restart unless-stopped -p 11434:11434 \
  -v /data/nomic/ollama:/root/.ollama -e OLLAMA_KEEP_ALIVE=-1 \
  ollama/ollama:${OLLAMA_VERSION}
docker exec nomic ollama list                   # shows nomic-embed-text:latest

export NOMIC_URL=http://${MODELS_HOST}:11434
export NOMIC_MODEL=nomic-embed-text
```

`--restart unless-stopped` brings it back after a reboot. If a host firewall blocks the port, open it: `sudo firewall-cmd --permanent --add-port=11434/tcp && sudo firewall-cmd --reload`.

**8.3 Check the cluster can reach it**

```bash
kubectl -n ${ES_NS} exec ${CLUSTER}-es-default-0 -c elasticsearch -- \
  curl -s -m 10 ${NOMIC_URL}/v1/embeddings -H 'Content-Type: application/json' \
  -d "{\"model\":\"${NOMIC_MODEL}\",\"input\":\"hello\"}" | head -c 200; echo
# expect: {"object":"list","data":[{"object":"embedding","embedding":[0.01...
```

This copy makes the same kind of vectors as the old server only if both run the same model version. For new indexes in this cluster that does not matter: index and search both use this copy.

## Step 9 — Connect nomic to Elasticsearch

This step is the same for all three ways; only `NOMIC_URL` differs. Ollama, TEI and most other model servers speak the OpenAI embeddings format, so Elasticsearch's `openai` service can call them. Elasticsearch requires an API key in the request; if nomic does not check one, any text works.

**9.1 Create the endpoint.** Elasticsearch calls nomic once while creating it, so success here also proves the connection.

```bash
echo ${NOMIC_URL} ${NOMIC_MODEL}   # Way A: the URL you have; Way B: relay (Step 7); Way C: Linux computer (Step 8)

curl -s -u "elastic:$ELASTIC_PW" -X PUT "http://${ES_IP}:9200/_inference/text_embedding/nomic" \
  -H 'Content-Type: application/json' -d @- <<EOF
{
  "service": "openai",
  "service_settings": {
    "api_key": "not-used",
    "model_id": "${NOMIC_MODEL}",
    "url": "${NOMIC_URL}/v1/embeddings"
  }
}
EOF

# a test embedding: returns a list of numbers
curl -s -u "elastic:$ELASTIC_PW" -X POST "http://${ES_IP}:9200/_inference/text_embedding/nomic" \
  -H 'Content-Type: application/json' -d '{ "input": "hello world" }' | head -c 300; echo
```

If the nomic server needs an API key, put the real key in `api_key`; Elasticsearch sends it as `Authorization: Bearer <key>`, and the relay passes it on.

**9.2 Use it for semantic search,** the same way as E5 in Step 5, with `"inference_id": "nomic"`:

```bash
curl -s -u "elastic:$ELASTIC_PW" -X PUT "http://${ES_IP}:9200/docs-nomic" -H 'Content-Type: application/json' -d '{
  "mappings": { "properties": { "content": { "type": "semantic_text", "inference_id": "nomic" } } }
}'

curl -s -u "elastic:$ELASTIC_PW" -X POST "http://${ES_IP}:9200/docs-nomic/_doc?refresh" -H 'Content-Type: application/json' \
  -d '{ "content": "ECK runs Elasticsearch on Kubernetes" }'

curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/docs-nomic/_search?pretty" -H 'Content-Type: application/json' \
  -d '{ "query": { "semantic": { "field": "content", "query": "how do I run search on k8s?" } } }'
```

Three things to know:

- **Keep nomic reachable.** If it stops answering, indexing into `docs-nomic` fails and searches on it return errors; E5 indexes are not affected. Way A and B depend on the old server and the network path to it; Way B also on the `nomic-proxy` service; Way C on the `nomic` container.
- **Quality.** Nomic is trained to see `search_query:` in front of queries and `search_document:` in front of documents. Elasticsearch sends the text as it is, so results can be a little weaker than in the other environment if that one adds the prefixes.
- **One model per index.** The vectors in `docs-nomic` only make sense with nomic. To move an index to E5, re-index it into a new index with `"inference_id": "e5"`.

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `curl -sI` in Step 2 hangs or is refused | Python server stopped, wrong `MODELS_HOST`, or a firewall on port 8080 | Check the server's terminal; use the IP the pods can reach; open TCP 8080 |
| Step 4 fails with a download or "not found" error | The setting is missing on a pod, or the URL or file names are wrong | Re-run the `grep` loop in Step 3; `curl -sI` each `_linux-x86_64` file from a pod |
| Step 4 times out | The download is still running | Wait, then run the `_stats` check. Re-send the PUT only if the endpoint does not exist |
| Step 4 or 9.1 says the endpoint already exists | An earlier attempt created it | `curl -s -u "elastic:$ELASTIC_PW" -X DELETE "http://${ES_IP}:9200/_inference/text_embedding/<e5 or nomic>"`, then retry |
| State stays `starting`, or the error mentions memory | The model does not fit in the ML memory of the 6 GiB pods | Raise `memory` (request and limit) in `elasticsearch.yaml`, for example to 8Gi, and apply |
| The error mentions the platform or CPU | The nodes are not Linux x86_64 | Use `"model_id": ".multilingual-e5-small"` (the generic files) |
| Search says the inference endpoint is not found | The endpoint has another name | `curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_inference/_all?pretty"` |
| 7.2 or 8.3 hangs or is refused from the cluster | Firewall on port 11434 of the Linux computer, or the relay or container is not running | Open TCP 11434; `systemctl status nomic-proxy` (Way B) or `docker ps` (Way C) |
| The relay answers "nomic not reachable" (502) | The Linux computer lost its path to `${NOMIC_REMOTE}` | Repeat test 2 of Step 6 on the Linux computer; `journalctl -u nomic-proxy -n 50` |
| `nomic-proxy` service fails to start | Wrong file path, or port 11434 already in use | `journalctl -u nomic-proxy -n 50`; `sudo ss -ltnp \| grep 11434` |
| Answer says the model is not found | `NOMIC_MODEL` differs from the server's name | `curl -s ${NOMIC_REMOTE}/v1/models`, fix `NOMIC_MODEL`, redo 9.1 |
| Answer is 401 or 403 | The nomic server needs an API key | Put the key in `api_key` in 9.1 (delete and recreate the endpoint) |
| `docker exec nomic ollama list` is empty (Way C) | The archive was unpacked into the wrong folder | The folder `/data/nomic/ollama/models/manifests` must exist; redo 8.2 |
| Indexing or search on `docs-nomic` fails after it worked | nomic stopped answering | Way A: the old server or the network; Way B: `systemctl status nomic-proxy` and the old server; Way C: `docker ps -a`, then `docker start nomic` |
| "Model definition truncated. Unable to deserialize trained model definition" | The model was started before its download finished, or a broken download is stored (interrupted transfer, server stopped early, or a server that ignores partial requests) | Delete the endpoint and the stored model (below), check the files with `sha256sum`, serve them with `serve-models.py`, then redo Step 4 in order: 4.1, wait for `fully_defined` true in 4.2, then 4.3 |

Delete a broken E5 attempt before retrying ("not found" answers are fine):

```bash
curl -s -u "elastic:$ELASTIC_PW" -X DELETE "http://${ES_IP}:9200/_inference/text_embedding/e5?force=true"; echo
curl -s -u "elastic:$ELASTIC_PW" -X DELETE "http://${ES_IP}:9200/_ml/trained_models/.multilingual-e5-small_linux-x86_64?force=true"; echo
```

## Sources

- [Elastic docs: E5, including the air-gapped install and the file names](https://www.elastic.co/docs/explore-analyze/machine-learning/nlp/ml-nlp-e5)
- [Elastic docs: ELSER, air-gapped install with an HTTP server](https://www.elastic.co/docs/explore-analyze/machine-learning/nlp/ml-nlp-elser)
- [Elastic docs: models Elasticsearch can import](https://www.elastic.co/guide/en/machine-learning/8.19/ml-nlp-model-ref.html)
- [Elastic docs: OpenAI inference service, for OpenAI-compatible APIs](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-inference-put-openai)
- [Elastic docs: connecting local models with an OpenAI-compatible API](https://www.elastic.co/docs/solutions/search/semantic-search/using-openai-compatible-models)
- [Elastic Search Labs: troubleshooting ML inference ("Model definition truncated")](https://www.elastic.co/search-labs/blog/ml-inference-pipelines-bottlenecks)
- [Ollama: OpenAI compatibility](https://docs.ollama.com/api/openai-compatibility)
- [Hugging Face TEI: supported models](https://huggingface.co/docs/text-embeddings-inference/supported_models)
