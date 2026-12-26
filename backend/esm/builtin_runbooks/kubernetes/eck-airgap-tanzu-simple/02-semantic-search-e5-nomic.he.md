---
topic: חיפוש סמנטי
---

# Runbook מהיר: חיפוש סמנטי עם E5 ו-nomic ב-Elasticsearch ‏air-gapped

נכתב ב-2026-11-30, עודכן ב-2026-12-01. גרסה מתעדכנת: ‏[Claude doc](https://claude.ai/artifact/NxcgZLmUcFC5fj1j8ouVWB). שני כלי העזר ב-Python שהוא משתמש בהם נמצאים ב-[`scripts/`](scripts/): ‏[`serve-models.py`](scripts/serve-models.py) ו-[`nomic-proxy.py`](scripts/nomic-proxy.py).

## לפני שמתחילים

אחרי שלבים 1–5, מודל ה-E5 ‏(`multilingual-e5-small`) רץ בתוך ה-cluster של Elasticsearch, ו-index יכול לעשות איתו חיפוש סמנטי. בדרך כלל Elasticsearch מוריד את E5 מהאינטרנט; כאן שרת HTTP זמני בשרת ה-Linux שלכם מגיש לו את הקבצים במקום. שלבים 6–9 מחברים את מודל nomic כאפשרות שנייה.

**מגדירים את המשתנים האלה פעם אחת** ב-shell בשרת ה-Linux שיש בו `kubectl`. הערכים שמוצגים מומצאים.

```bash
export ES_NS=elastic                          # namespace of the cluster
export CLUSTER=es-prod                        # name of the cluster
export MODELS_DIR=/data/ml-models             # folder for the E5 files on the Linux server
export MODELS_HOST=10.0.0.20                  # IP of the Linux server, as the pods see it
export ES_IP=$(kubectl -n ${ES_NS} get svc ${CLUSTER}-es-http -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
export ELASTIC_PW=$(kubectl -n ${ES_NS} get secret ${CLUSTER}-es-elastic-user -o go-template='{{.data.elastic | base64decode}}')
```

**מה צריך:**

- מחשב עם גישה לאינטרנט, לשלב 1 בלבד.
- ‏`python3` בשרת ה-Linux, ו-pods שיכולים להגיע אליו ב-TCP 8080.
- ה-`elasticsearch.yaml` שעשיתם לו apply כשפרסתם את ה-cluster.
- ‏Rolling restart בשלב 3, pod אחד בכל פעם. ה-cluster נשאר זמין במהלכו.

## שלב 1 — הורדת קבצי E5 ‏(מחשב עם גישה לאינטרנט)

מורידים שתי גרסאות, שלושה קבצים לכל אחת: הגרסה הכללית, והגרסה המותאמת ל-Linux על Intel/AMD ‏(`_linux-x86_64`), שה-nodes של Tanzu ישתמשו בה.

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

מעבירים את התיקייה `ml-models` לתוך ה-air gap, ל-`${MODELS_DIR}` בשרת ה-Linux.

## שלב 2 — הגשת הקבצים ב-HTTP ‏(שרת ה-Linux)

השרת צריך לרוץ רק עד ששלב 4 מסתיים; אחרי זה Elasticsearch שומר עותק משלו של המודל. אסור לו לבקש סיסמה, כי ה-downloader של המודלים ב-Elasticsearch לא יכול להתחבר עם סיסמה.

משתמשים ב-[`scripts/serve-models.py`](scripts/serve-models.py), לא ב-`python3 -m http.server`. אם Elasticsearch מבקש קובץ בחלקים, שרת ה-Python המובנה מתעלם מזה ושולח כל פעם את כל הקובץ, והמודל עלול להישמר לא שלם ("Model definition truncated"). השרת הזה עונה נכון על כל חלק וצריך רק Python.

**2.1 מעתיקים אותו** ל-`/data/serve-models.py` בשרת ה-Linux.

**2.2 מפעילים אותו** בטרמינל שני ומשאירים אותו רץ עד סוף שלב 4:

```bash
python3 /data/serve-models.py 8080 ${MODELS_DIR}
# if a host firewall blocks the port (firewalld): sudo firewall-cmd --add-port=8080/tcp
```

**2.3 בודקים** מ-pod של Elasticsearch, בטרמינל הראשון:

```bash
F=http://${MODELS_HOST}:8080/multilingual-e5-small_linux-x86_64.pt
kubectl -n ${ES_NS} exec ${CLUSTER}-es-default-0 -c elasticsearch -- curl -sI $F | head -1          # HTTP/1.0 200 OK
kubectl -n ${ES_NS} exec ${CLUSTER}-es-default-0 -c elasticsearch -- \
  curl -s -o /dev/null -w '%{http_code}\n' -H 'Range: bytes=0-99' $F                             # 206
```

בודקים גם שהקבצים הגיעו שלמים: ‏`sha256sum ${MODELS_DIR}/*` צריך להדפיס את אותם ערכים כמו במחשב שבו הורדתם אותם.

## שלב 3 — מפנים את Elasticsearch לקבצים

הגדרה חדשה אחת, `xpack.ml.model_repository`, נכנסת תחת `config:` ב-`elasticsearch.yaml`. הפקודה שלמטה מוסיפה אותה מיד אחרי שורת ה-GeoIP:

```bash
cp elasticsearch.yaml elasticsearch.yaml.bak
sed -i "/ingest.geoip.downloader.enabled: false/a\      xpack.ml.model_repository: http://${MODELS_HOST}:8080" elasticsearch.yaml
grep -n -A1 geoip elasticsearch.yaml        # the new line must sit directly under it, same indent
```

התוצאה נראית כך:

```yaml
    config:
      ingest.geoip.downloader.enabled: false
      xpack.ml.model_repository: http://10.0.0.20:8080
      xpack.security.authc.realms.active_directory.ad1:
```

עושים apply. ‏ECK מפעיל מחדש את 3 ה-pods אחד בכל פעם ומחכה לירוק ביניהם.

```bash
kubectl apply -f elasticsearch.yaml
kubectl -n ${ES_NS} get elasticsearch -w       # wait for PHASE Ready and HEALTH green; Ctrl+C

# every pod has the setting
for i in 0 1 2; do
  kubectl -n ${ES_NS} exec ${CLUSTER}-es-default-$i -c elasticsearch -- \
    grep model_repository /usr/share/elasticsearch/config/elasticsearch.yml
done
```

## שלב 4 — יצירת ה-endpoint של E5

עושים את זה בשני חלקים: קודם מורידים את המודל ומחכים שיישמר במלואו, ואז יוצרים את ה-endpoint, שמפעיל אותו. הפעלת מודל לפני שההורדה שלו הסתיימה היא מה שגורם ל-"Model definition truncated".

**4.1 מורידים את המודל ומחכים.** זה יכול לקחת כמה דקות; הטרמינל של השרת מראה את הבקשות.

```bash
curl -s -u "elastic:$ELASTIC_PW" -X PUT \
  "http://${ES_IP}:9200/_ml/trained_models/.multilingual-e5-small_linux-x86_64?wait_for_completion=true" \
  -H 'Content-Type: application/json' -d '{ "input": { "field_names": ["text_field"] } }'
```

**4.2 בודקים שהוא שלם.** ממשיכים רק כשזה אומר `true`; אם זה אומר `false`, מחכים ובודקים שוב.

```bash
curl -s -u "elastic:$ELASTIC_PW" \
  "http://${ES_IP}:9200/_ml/trained_models/.multilingual-e5-small_linux-x86_64?include=definition_status&pretty" | grep fully_defined
# expect: "fully_defined" : true
```

**4.3 יוצרים את ה-endpoint.** הוא מוצא את המודל השמור ומפעיל אותו. שם ה-endpoint הוא `e5`; שלב 5 מתייחס אליו בשם הזה.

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

**4.4 בודקים שהוא רץ**

```bash
# deployment state: "started"
curl -s -u "elastic:$ELASTIC_PW" \
  "http://${ES_IP}:9200/_ml/trained_models/.multilingual-e5-small_linux-x86_64/_stats?pretty" | grep '"state"'

# a test embedding: returns a list of numbers
curl -s -u "elastic:$ELASTIC_PW" -X POST "http://${ES_IP}:9200/_inference/text_embedding/e5" \
  -H 'Content-Type: application/json' -d '{ "input": "hello world" }' | head -c 300; echo
```

כשהמצב הוא `started`, עוצרים את השרת עם Ctrl+C. אפשר לראות את המודל גם ב-Kibana תחת **Machine Learning → Trained Models**.

## שלב 5 — משתמשים בזה לחיפוש סמנטי

שדה `semantic_text` עושה את כל העבודה: Elasticsearch הופך כל מסמך לווקטורים עם `e5` כשכותבים אותו, והופך את השאילתה לווקטור כשמחפשים. לא צריך ingest pipeline.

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

החיפוש מחזיר את המסמך עם score. ‏E5 רב-לשוני, ולכן שאילתה בעברית מוצאת גם טקסט באנגלית. למידע שלכם, משתמשים ב-`semantic_text` עם `"inference_id": "e5"` בכל שדה שרוצים לחפש בו לפי משמעות.

## Nomic: שלוש דרכים לחבר אותו

יש לכם רק את ה-URL של nomic, לא את השרת שלו, ולכן אי אפשר להעתיק ממנו קבצים. ‏Nomic גם לא יכול לרוץ בתוך Elasticsearch כמו E5: ‏Elasticsearch מייבא רק ארכיטקטורות מודלים מסוימות, והארכיטקטורה של nomic היא לא אחת מהן. לכן Elasticsearch קורא ל-nomic ב-HTTP דרך inference endpoint, ושלב 6 אומר באיזו משלוש הדרכים הקריאה מגיעה אליו:

- **דרך A: ישירה.** ה-cluster החדש יכול להגיע ל-URL. רק שלב 9.
- **דרך B: ממסר.** רק מחשב ה-Linux שלכם יכול להגיע ל-URL. ממסר Python קטן עליו מעביר את הבקשות של ה-cluster ל-nomic ובחזרה. שלבים 7 ו-9.
- **דרך C: עותק חדש.** שום דבר בסביבה שלכם לא יכול להגיע ל-URL. ‏nomic-embed-text הוא מודל ציבורי, ולכן מורידים אותו במחשב עם גישה לאינטרנט ומריצים אותו במחשב ה-Linux שלכם. שלבים 8 ו-9.

בדרכים A ו-B, הטקסט של המסמכים שלכם עובר לסביבה השנייה כדי להפוך לווקטורים; בודקים שזה מותר. בכל הדרכים, שרת ה-nomic צריך להישאר זמין: ‏Elasticsearch קורא לו בכל פעם שכותבים ל-index של nomic ובכל פעם שמישהו מחפש בו.

## שלב 6 — בודקים את ה-URL מה-cluster וממחשב ה-Linux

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

תשובה שמתחילה ב-`{"object":"list","data":[{"object":"embedding"` אומרת שזה עובד. כלום, timeout או "connection refused" אומרים שאין דרך.

| מה-cluster | ממחשב ה-Linux | דרך | הלאה |
| --- | --- | --- | --- |
| עובד | (לא צריך) | A | ‏`export NOMIC_URL=${NOMIC_REMOTE}`, ואז שלב 9 |
| אין דרך | עובד | B | שלב 7 |
| אין דרך | אין דרך | C | שלב 8 |

אם התשובה אומרת שהמודל לא נמצא, השרת משתמש בשם אחר. מציגים את השמות שלו עם `curl -s ${NOMIC_REMOTE}/v1/models` ‏(Ollama עונה גם ל-`/api/tags`), מגדירים את `NOMIC_MODEL` לשם הנכון ובודקים שוב. אם השרת מבקש API key, מוסיפים `-H "Authorization: Bearer <key>"` לבדיקה ומשתמשים במפתח הזה בשלב 9.

## שלב 7 — דרך B: ממסר דרך מחשב ה-Linux

הממסר, [`scripts/nomic-proxy.py`](scripts/nomic-proxy.py), הוא קובץ Python אחד שלא צריך חבילות נוספות. ה-cluster קורא למחשב ה-Linux בפורט 11434; הממסר מעביר כל בקשה, כולל API key אם יש, ל-`${NOMIC_REMOTE}` ומחזיר את התשובה. אם nomic למטה, ה-cluster מקבל שגיאה ברורה, "nomic not reachable".

**7.1 מעתיקים את הממסר** ל-`/opt/nomic-proxy/nomic-proxy.py` ‏(קודם `sudo mkdir -p /opt/nomic-proxy`).

**7.2 מנסים אותו.** מפעילים אותו בטרמינל אחד:

```bash
python3 /opt/nomic-proxy/nomic-proxy.py 11434 ${NOMIC_REMOTE}   # prints: Relaying 0.0.0.0:11434 -> ...
```

בטרמינל שני (עם אותם משתנים מוגדרים), קוראים לו מה-cluster:

```bash
export NOMIC_URL=http://${MODELS_HOST}:11434
kubectl -n ${ES_NS} exec ${CLUSTER}-es-default-0 -c elasticsearch -- \
  curl -s -m 10 ${NOMIC_URL}/v1/embeddings -H 'Content-Type: application/json' \
  -d "{\"model\":\"${NOMIC_MODEL}\",\"input\":\"hello\"}" | head -c 200; echo
```

אם התשובה מתחילה ב-`{"object":"list"`, עוצרים את הממסר עם Ctrl+C. אם firewall בשרת חוסם את הפורט, פותחים אותו: ‏`sudo firewall-cmd --permanent --add-port=11434/tcp && sudo firewall-cmd --reload`.

**7.3 מריצים אותו באופן קבוע** כשירות מערכת שעולה עם ה-boot ומופעל מחדש אם הוא נעצר. ה-unit נמצא גם ב-[`manifests/nomic-proxy.service`](manifests/nomic-proxy.service).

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

אחר כך עוברים לשלב 9 עם `NOMIC_URL=http://${MODELS_HOST}:11434`.

## שלב 8 — דרך C: עותק חדש במחשב ה-Linux

‏nomic-embed-text ציבורי, ולכן אפשר להוריד את אותו מודל במחשב עם גישה לאינטרנט ולהריץ אותו עם Ollama במחשב ה-Linux שלכם. המודל נשאר תיקייה רגילה בדיסק; ‏Docker רק מריץ את תוכנת Ollama.

**8.1 במחשב עם גישה לאינטרנט ו-Docker.** משתמשים במספר גרסה קבוע של Ollama במקום `latest`, כדי שתדעו מה העברתם.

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

מעבירים את `ollama.tar` ואת `nomic-ollama.tgz` לתוך ה-air gap, ל-`/data/nomic` במחשב ה-Linux שלכם.

**8.2 במחשב ה-Linux**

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

‏`--restart unless-stopped` מחזיר אותו אחרי reboot. אם firewall בשרת חוסם את הפורט, פותחים אותו: ‏`sudo firewall-cmd --permanent --add-port=11434/tcp && sudo firewall-cmd --reload`.

**8.3 בודקים שה-cluster מגיע אליו**

```bash
kubectl -n ${ES_NS} exec ${CLUSTER}-es-default-0 -c elasticsearch -- \
  curl -s -m 10 ${NOMIC_URL}/v1/embeddings -H 'Content-Type: application/json' \
  -d "{\"model\":\"${NOMIC_MODEL}\",\"input\":\"hello\"}" | head -c 200; echo
# expect: {"object":"list","data":[{"object":"embedding","embedding":[0.01...
```

העותק הזה מייצר אותו סוג של ווקטורים כמו השרת הישן רק אם שניהם מריצים את אותה גרסת מודל. ל-indexes חדשים ב-cluster הזה זה לא משנה: גם הכתיבה וגם החיפוש משתמשים בעותק הזה.

## שלב 9 — מחברים את nomic ל-Elasticsearch

השלב הזה זהה בכל שלוש הדרכים; רק `NOMIC_URL` שונה. ‏Ollama, ‏TEI ורוב שרתי המודלים האחרים מדברים בפורמט ה-embeddings של OpenAI, ולכן השירות `openai` של Elasticsearch יכול לקרוא להם. ‏Elasticsearch דורש API key בבקשה; אם nomic לא בודק אותו, כל טקסט עובד.

**9.1 יוצרים את ה-endpoint.** ‏Elasticsearch קורא ל-nomic פעם אחת כשהוא יוצר אותו, ולכן הצלחה כאן מוכיחה גם את החיבור.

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

אם שרת ה-nomic צריך API key, שמים את המפתח האמיתי ב-`api_key`; ‏Elasticsearch שולח אותו כ-`Authorization: Bearer <key>`, והממסר מעביר אותו הלאה.

**9.2 משתמשים בזה לחיפוש סמנטי,** באותה דרך כמו E5 בשלב 5, עם `"inference_id": "nomic"`:

```bash
curl -s -u "elastic:$ELASTIC_PW" -X PUT "http://${ES_IP}:9200/docs-nomic" -H 'Content-Type: application/json' -d '{
  "mappings": { "properties": { "content": { "type": "semantic_text", "inference_id": "nomic" } } }
}'

curl -s -u "elastic:$ELASTIC_PW" -X POST "http://${ES_IP}:9200/docs-nomic/_doc?refresh" -H 'Content-Type: application/json' \
  -d '{ "content": "ECK runs Elasticsearch on Kubernetes" }'

curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/docs-nomic/_search?pretty" -H 'Content-Type: application/json' \
  -d '{ "query": { "semantic": { "field": "content", "query": "how do I run search on k8s?" } } }'
```

שלושה דברים שכדאי לדעת:

- **nomic צריך להישאר זמין.** אם הוא מפסיק לענות, הכתיבה ל-`docs-nomic` נכשלת וחיפושים בו מחזירים שגיאות; ה-indexes של E5 לא מושפעים. דרכים A ו-B תלויות בשרת הישן ובדרך ברשת אליו; דרך B גם בשירות `nomic-proxy`; דרך C ב-container ‏`nomic`.
- **איכות.** ‏Nomic אומן לראות `search_query:` לפני שאילתות ו-`search_document:` לפני מסמכים. ‏Elasticsearch שולח את הטקסט כמו שהוא, ולכן התוצאות יכולות להיות מעט חלשות יותר מאשר בסביבה השנייה, אם היא מוסיפה את הקידומות.
- **מודל אחד לכל index.** לווקטורים ב-`docs-nomic` יש משמעות רק עם nomic. כדי להעביר index ל-E5, עושים לו re-index לתוך index חדש עם `"inference_id": "e5"`.

## פתרון תקלות

| תסמין | סיבה סבירה | תיקון |
| --- | --- | --- |
| ‏`curl -sI` בשלב 2 נתקע או נדחה | שרת ה-Python נעצר, ‏`MODELS_HOST` שגוי, או firewall על פורט 8080 | בודקים את הטרמינל של השרת; משתמשים ב-IP שה-pods מגיעים אליו; פותחים TCP 8080 |
| שלב 4 נכשל עם שגיאת הורדה או "not found" | ההגדרה חסרה ב-pod, או שה-URL או שמות הקבצים שגויים | מריצים שוב את לולאת ה-`grep` בשלב 3; ‏`curl -sI` לכל קובץ `_linux-x86_64` מ-pod |
| שלב 4 נגמר ב-timeout | ההורדה עדיין רצה | מחכים, ואז מריצים את בדיקת ה-`_stats`. שולחים שוב את ה-PUT רק אם ה-endpoint לא קיים |
| שלב 4 או 9.1 אומר שה-endpoint כבר קיים | ניסיון קודם יצר אותו | ‏`curl -s -u "elastic:$ELASTIC_PW" -X DELETE "http://${ES_IP}:9200/_inference/text_embedding/<e5 or nomic>"`, ואז מנסים שוב |
| המצב נשאר `starting`, או שהשגיאה מזכירה זיכרון | המודל לא נכנס בזיכרון ה-ML של pods עם 6 GiB | מגדילים את `memory` ‏(request ו-limit) ב-`elasticsearch.yaml`, למשל ל-8Gi, ועושים apply |
| השגיאה מזכירה את הפלטפורמה או את ה-CPU | ה-nodes הם לא Linux x86_64 | משתמשים ב-`"model_id": ".multilingual-e5-small"` (הקבצים הכלליים) |
| חיפוש אומר שה-inference endpoint לא נמצא | ל-endpoint יש שם אחר | ‏`curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_inference/_all?pretty"` |
| ‏7.2 או 8.3 נתקעים או נדחים מה-cluster | firewall על פורט 11434 במחשב ה-Linux, או שהממסר או ה-container לא רצים | פותחים TCP 11434; ‏`systemctl status nomic-proxy` ‏(דרך B) או `docker ps` ‏(דרך C) |
| הממסר עונה "nomic not reachable" ‏(502) | למחשב ה-Linux אבדה הדרך ל-`${NOMIC_REMOTE}` | חוזרים על בדיקה 2 של שלב 6 במחשב ה-Linux; ‏`journalctl -u nomic-proxy -n 50` |
| השירות `nomic-proxy` לא עולה | נתיב קובץ שגוי, או שפורט 11434 כבר תפוס | ‏`journalctl -u nomic-proxy -n 50`; ‏`sudo ss -ltnp \| grep 11434` |
| התשובה אומרת שהמודל לא נמצא | ‏`NOMIC_MODEL` שונה מהשם בשרת | ‏`curl -s ${NOMIC_REMOTE}/v1/models`, מתקנים את `NOMIC_MODEL`, ועושים שוב את 9.1 |
| התשובה היא 401 או 403 | שרת ה-nomic צריך API key | שמים את המפתח ב-`api_key` ב-9.1 (מוחקים ויוצרים מחדש את ה-endpoint) |
| ‏`docker exec nomic ollama list` ריק (דרך C) | הארכיון חולץ לתיקייה הלא נכונה | התיקייה `/data/nomic/ollama/models/manifests` צריכה להיות קיימת; עושים שוב את 8.2 |
| כתיבה או חיפוש ב-`docs-nomic` נכשלים אחרי שזה עבד | ‏nomic הפסיק לענות | דרך A: השרת הישן או הרשת; דרך B: ‏`systemctl status nomic-proxy` והשרת הישן; דרך C: ‏`docker ps -a`, ואז `docker start nomic` |
| ‏"Model definition truncated. Unable to deserialize trained model definition" | המודל הופעל לפני שההורדה שלו הסתיימה, או שנשמרה הורדה פגומה (העברה שנקטעה, שרת שנעצר מוקדם, או שרת שמתעלם מבקשות חלקיות) | מוחקים את ה-endpoint ואת המודל השמור (למטה), בודקים את הקבצים עם `sha256sum`, מגישים אותם עם `serve-models.py`, ואז עושים שוב את שלב 4 לפי הסדר: ‏4.1, מחכים ל-`fully_defined` ‏true ב-4.2, ואז 4.3 |

מוחקים ניסיון E5 שבור לפני שמנסים שוב (תשובות "not found" תקינות):

```bash
curl -s -u "elastic:$ELASTIC_PW" -X DELETE "http://${ES_IP}:9200/_inference/text_embedding/e5?force=true"; echo
curl -s -u "elastic:$ELASTIC_PW" -X DELETE "http://${ES_IP}:9200/_ml/trained_models/.multilingual-e5-small_linux-x86_64?force=true"; echo
```

## מקורות

- [Elastic: ‏E5, כולל ההתקנה ב-air gap ושמות הקבצים](https://www.elastic.co/docs/explore-analyze/machine-learning/nlp/ml-nlp-e5)
- [Elastic: ‏ELSER, התקנה ב-air gap עם שרת HTTP](https://www.elastic.co/docs/explore-analyze/machine-learning/nlp/ml-nlp-elser)
- [Elastic: המודלים ש-Elasticsearch יכול לייבא](https://www.elastic.co/guide/en/machine-learning/8.19/ml-nlp-model-ref.html)
- [Elastic: שירות ה-inference של OpenAI, ל-APIs תואמי OpenAI](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-inference-put-openai)
- [Elastic: חיבור מודלים מקומיים עם API תואם OpenAI](https://www.elastic.co/docs/solutions/search/semantic-search/using-openai-compatible-models)
- [Elastic Search Labs: פתרון תקלות ב-ML inference ‏("Model definition truncated")](https://www.elastic.co/search-labs/blog/ml-inference-pipelines-bottlenecks)
- [Ollama: תאימות ל-OpenAI](https://docs.ollama.com/api/openai-compatibility)
- [Hugging Face TEI: המודלים הנתמכים](https://huggingface.co/docs/text-embeddings-inference/supported_models)
