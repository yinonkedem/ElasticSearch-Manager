---
topic: Logstash
---

# הוספת Logstash: ‏Logstash על ECK ליד ה-cluster הקיים, עם pipelines מ-Kibana ‏(Tanzu, ‏air-gapped)

נכתב ב-2026-12-02.

## לפני שמתחילים

ה-runbook הזה מוסיף pod אחד של Logstash ל-cluster שבניתם לפי [01-deploy.md](01-deploy.md). אותו operator של ECK מנהל אותו, באותו namespace. ‏ECK מחבר אותו ל-Elasticsearch לבד: הוא יוצר משתמש Logstash ב-Elasticsearch ונותן ל-Logstash את הכתובת, את המשתמש ואת הסיסמה, כך שאתם לא מנהלים אף סיסמה.

את ה-pipelines כותבים ב-Kibana ‏(**Stack Management → Ingest → Logstash Pipelines**), לא בקובץ. זה ניהול ה-pipelines המרכזי של Elastic: ‏Kibana שומר כל pipeline ב-Elasticsearch, ו-Logstash בודק כל 5 שניות אם יש pipelines חדשים או שהשתנו, ומריץ אותם. זה דורש רישיון בתשלום; רישיון ה-Enterprise שלכם מכסה את זה.

| רכיב | ערך |
| --- | --- |
| גרסת Logstash | אותה גרסה כמו Elasticsearch ‏(9.3.3, או הגרסה ששדרגתם אליה) |
| Pods | 1, עם 1–2 CPU ו-2 GiB זיכרון |
| Pipelines | נכתבים ב-Kibana; ‏Logstash מריץ כל pipeline שיוצרים שם |
| דיסק | 10 GiB לכל pod, לתור על הדיסק: אירועים מחכים שם כל עוד אין גישה ל-Elasticsearch |
| פורטים | ‏5044 ל-Beats, דרך IP של LoadBalancer; ‏8080 לקלט בדיקה ו-9600 ל-API הניטור, רק בתוך ה-cluster |
| Image | ‏`${HARBOR}/${PROJECT}/logstash:<version>`, ב-project היחיד שלכם ב-Harbor |

**מגדירים את המשתנים האלה** ב-shell בשרת ה-Linux. משתמשים שוב בערכים מ-runbook הפריסה; הערכים שלמטה מומצאים.

```bash
export HARBOR=harbor.example.local
export PROJECT=elastic-images
export ES_NS=elastic
export CLUSTER=es-prod
export STORAGE_CLASS=vsan-default-policy
export ES_VERSION=9.3.3                          # must match the running Elasticsearch: check 1 below
export IMAGES_DIR=/data/elastic-images-logstash  # new, empty folder for the Logstash image
export ES_IP=$(kubectl -n ${ES_NS} get svc ${CLUSTER}-es-http -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
export ELASTIC_PW=$(kubectl -n ${ES_NS} get secret ${CLUSTER}-es-elastic-user -o go-template='{{.data.elastic | base64decode}}')
```

עובדים בתיקייה שמחזיקה את `elasticsearch.yaml` ואת `kibana.yaml` מ-runbook הפריסה, כך ש-`logstash.yaml` יגיע לידם.

**שש בדיקות מהירות**

1. **גרסה.** העמודה `VERSION` היא מה ש-`ES_VERSION` צריך להיות. אם שדרגתם לפי [03-upgrade.md](03-upgrade.md), זו הגרסה החדשה.
   ```bash
   kubectl -n ${ES_NS} get elasticsearch ${CLUSTER}
   ```
2. **רישיון.** ‏Pipelines מ-Kibana דורשים רישיון בתשלום.
   ```bash
   curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_license" | grep '"type"'   # enterprise
   ```
3. **ה-operator מכיר את Logstash.** ה-Helm chart של ECK מתקין את ה-CRD הזה; הוא חייב להיות קיים.
   ```bash
   kubectl get crd logstashes.logstash.k8s.elastic.co
   ```
4. **קיבולת.** ‏Worker אחד צריך 1 CPU ו-2 GiB פנויים מעבר למה שרץ עכשיו.
   ```bash
   kubectl describe nodes | grep -A8 'Allocated resources'
   ```
5. **LoadBalancer.** ל-load balancer של Tanzu צריך להיות עוד IP פנוי אחד ל-Logstash. אם אתם לא בטוחים, שואלים את מנהל ה-vSphere / NSX לפני שמתחילים.
6. **שולחים.** רושמים את המכונות שישלחו מידע. ה-firewall צריך לאפשר להן להגיע ל-IP החדש של ה-LoadBalancer ב-TCP 5044.

**הערת אבטחה:** כמו בשאר ההתקנה הזו, פורט 5044 הוא TCP רגיל בלי סיסמה. כל מי שמגיע ל-IP יכול לשלוח אירועים, ולכן מגבילים עם ה-firewall מי יכול להגיע אליו. כל מי שיש לו את ה-role ‏`logstash_admin` ב-Kibana (וכל `superuser`) יכול לשנות מה Logstash עושה, ולכן שומרים את ה-role הזה למנהלים שלכם. ‏Logstash מתחבר ל-Elasticsearch עם המשתמש ש-ECK יצר; הסיסמה שלו נשארת ב-secret של Kubernetes ואף פעם לא מופיעה ב-pipeline.

## שלב 1 — מכניסים את ה-image של Logstash ל-Harbor

באותה דרך כמו שלב 1 של runbook הפריסה, עם קובץ חדש אחד בתיקייה חדשה, כדי שה-images האחרים לא יידחפו שוב.

**1.1 במחשב ה-Windows עם גישה לאינטרנט** (הוא צריך Docker Desktop עם Linux containers; ב-[windows-downloads.md](windows-downloads.md) יש את הבדיקות החד-פעמיות). ב-PowerShell:

```powershell
$v   = "9.3.3"                                      # same value as ES_VERSION in "Before you start"
$dir = "C:\elastic-transfer\logstash-$v"
New-Item -ItemType Directory -Force $dir | Out-Null
Set-Location $dir
docker pull --platform linux/amd64 "docker.elastic.co/logstash/logstash:$v"
docker save --platform linux/amd64 -o "logstash-$v.tar" "docker.elastic.co/logstash/logstash:$v"

# checksum file for the check in 1.2 (written without a BOM, which Linux sha256sum cannot read)
$lines = Get-ChildItem -File | Where-Object Name -ne 'SHA256SUMS.txt' | ForEach-Object {
  '{0}  {1}' -f (Get-FileHash -Algorithm SHA256 $_.FullName).Hash.ToLower(), $_.Name
}
[IO.File]::WriteAllText("$PWD\SHA256SUMS.txt", ($lines -join "`n") + "`n")
Get-ChildItem                                        # logstash-9.3.3.tar, SHA256SUMS.txt
```

מעבירים את שני הקבצים לתוך ה-air gap, ל-`${IMAGES_DIR}` בשרת ה-Linux. משאירים את ה-`.tar` ארוז: לא פותחים אותו ב-Windows.

ממחשב Linux עם גישה לאינטרנט במקום זה: ‏`docker pull` ו-`docker save` כמו למעלה, ואז `sha256sum logstash-*.tar > SHA256SUMS.txt`.

**1.2 בשרת ה-Linux**

```bash
ls -lh ${IMAGES_DIR}                                 # logstash-9.3.3.tar, SHA256SUMS.txt
(cd ${IMAGES_DIR} && sha256sum -c SHA256SUMS.txt)    # logstash-9.3.3.tar: OK
bash scripts/push-images.sh                          # reads IMAGES_DIR; asks for your Harbor login once
```

**בדיקה:** הסקריפט מסתיים ברשימה של `${HARBOR}/${PROJECT}/logstash:${ES_VERSION}`. בממשק של Harbor, ה-project מראה עכשיו repository רביעי, `logstash`.

## שלב 2 — פריסת Logstash

הבלוק כותב את `logstash.yaml` עם המשתנים שלכם כבר בפנים, ואז עושה לו apply. שומרים את הקובץ: הוא התיעוד שלכם של הפריסה. אותו תוכן נמצא ב-[`manifests/logstash.yaml`](manifests/logstash.yaml) כתבנית ל-`envsubst`.

הלוכסנים ההפוכים ב-`\${ECK_ES_HOSTS}`, ‏`\${ECK_ES_USER}` ו-`\${ECK_ES_PASSWORD}` נמצאים שם בכוונה. הם מונעים מה-shell למלא את שלושת אלה, כך שהם מגיעים ל-Logstash כפי שנכתבו; ‏Logstash ממלא אותם כשהוא עולה.

```bash
cat > logstash.yaml <<EOF
apiVersion: logstash.k8s.elastic.co/v1alpha1
kind: Logstash
metadata:
  name: ${CLUSTER}
  namespace: ${ES_NS}
spec:
  version: ${ES_VERSION}                  # same version as Elasticsearch
  image: ${HARBOR}/${PROJECT}/logstash:${ES_VERSION}
  count: 1
  elasticsearchRefs:
  - name: ${CLUSTER}                      # the Elasticsearch cluster from 01-deploy.md
    clusterName: eck                      # -> ECK_ES_HOSTS, ECK_ES_USER, ECK_ES_PASSWORD
  config:                                 # logstash.yml
    xpack.management.enabled: true        # pipelines come from Kibana, not from this file
    xpack.management.pipeline.id: ["*"]   # run every pipeline created in Kibana
    xpack.management.elasticsearch.hosts: ["\${ECK_ES_HOSTS}"]
    xpack.management.elasticsearch.username: "\${ECK_ES_USER}"
    xpack.management.elasticsearch.password: "\${ECK_ES_PASSWORD}"
  services:
  - name: beats                           # -> service ${CLUSTER}-ls-beats
    service:
      spec:
        type: LoadBalancer                # senders connect to <EXTERNAL-IP>:5044
        ports:
        - name: beats
          port: 5044
          targetPort: 5044
          protocol: TCP
  - name: api                             # the monitoring API on 9600 (${CLUSTER}-ls-api)
    tls:
      selfSignedCertificate:
        disabled: true                    # plain http, no certificates
  podTemplate:
    spec:
      imagePullSecrets:
      - name: regcred
      containers:
      - name: logstash
        env:
        - name: LS_JAVA_OPTS
          value: "-Xms1g -Xmx1g"          # heap: half the memory
        resources:
          requests:
            cpu: "1"
            memory: 2Gi
          limits:
            cpu: "2"
            memory: 2Gi
  volumeClaimTemplates:
  - metadata:
      name: logstash-data                 # keep this exact name; holds the disk queue
    spec:
      accessModes: ["ReadWriteOnce"]
      storageClassName: ${STORAGE_CLASS}
      resources:
        requests:
          storage: 10Gi
EOF

grep -cF '${ECK_ES_' logstash.yaml                 # 3: the variables survived
kubectl apply -f logstash.yaml
kubectl -n ${ES_NS} get logstash -w                # wait for HEALTH green, AVAILABLE 1, EXPECTED 1; Ctrl+C
```

מה כל חלק עושה:

| חלק | מה הוא עושה |
| --- | --- |
| `elasticsearchRefs` | ‏ECK יוצר את משתמש ה-Logstash ב-Elasticsearch ונותן ל-pod את `ECK_ES_HOSTS`, ‏`ECK_ES_USER` ו-`ECK_ES_PASSWORD`. המשתמש הזה יכול גם לקרוא את ה-pipelines ששומרים ב-Kibana, ולכן Logstash לא צריך משתמש שני. |
| `config` | הגדרות ה-`xpack.management` גורמות ל-Logstash לקחת את ה-pipelines שלו מ-Kibana. ‏`["*"]` אומר שכל pipeline שיוצרים שם רץ על ה-Logstash הזה. |
| `services` | ‏`beats` מקבל IP של LoadBalancer לפורט 5044. כל פורט אחר ש-pipeline של Kibana מאזין לו צריך להתווסף כאן גם הוא (שלב 7). ‏`api` נשאר בתוך ה-cluster; ‏ECK היה מגיש אותו ב-https כברירת מחדל, וזה מכבה את זה. |
| `podTemplate` | מושך מ-Harbor עם `regcred`, כמו ה-pods האחרים, וקובע את הגודל. |
| `volumeClaimTemplates` | ‏10 GiB לכל pod לתור על הדיסק שמפעילים בשלב 4. השם שלו חייב להישאר `logstash-data`, התיקייה שבה Logstash שומר את המידע שלו. |

אין pipeline בקובץ הזה. ‏Logstash מתעלם מ-pipelines מקומיים כשהוא לוקח אותם מ-Kibana.

## שלב 3 — בדיקת Logstash

‏Logstash עלה, אבל עדיין אין לו מה להריץ: את ה-pipeline יוצרים בשלב 4.

```bash
kubectl -n ${ES_NS} get pod ${CLUSTER}-ls-0 -o wide           # 1/1 Running
kubectl -n ${ES_NS} get pvc logstash-data-${CLUSTER}-ls-0     # Bound, 10Gi
kubectl -n ${ES_NS} get svc ${CLUSTER}-ls-beats               # EXTERNAL-IP = the address senders use
export LS_IP=$(kubectl -n ${ES_NS} get svc ${CLUSTER}-ls-beats -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
kubectl -n ${ES_NS} logs ${CLUSTER}-ls-0 -c logstash | grep -iE 'error|license'   # expect nothing
```

ה-API של הניטור עונה בתוך ה-cluster. ‏`port-forward` מביא אותו לשרת ה-Linux לרגע:

```bash
kubectl -n ${ES_NS} port-forward svc/${CLUSTER}-ls-api 9600:9600 >/dev/null & PF=$!
sleep 3
curl -s "http://localhost:9600/?pretty" | grep -E '"version"|"status"'        # "status" : "green"
kill $PF
```

## שלב 4 — יצירת ה-pipeline ב-Kibana

מתחברים ל-Kibana כ-`elastic` או כמנהל AD ‏(role ‏`superuser`). פותחים את **Stack Management → Ingest → Logstash Pipelines → Create pipeline**, וממלאים:

| שדה | ערך |
| --- | --- |
| Pipeline ID | ‏`main` (אותיות, ספרות, `_` ו-`-`; חייב להתחיל באות או ב-`_`) |
| Description | Beats to Elasticsearch |
| Pipeline | הטקסט שלמטה |
| Queue type | ‏`persisted`, כדי שאירועים יחכו על הדיסק כל עוד אין גישה ל-Elasticsearch |
| Queue max bytes | ‏`4` ‏`gb` |
| שאר ההגדרות | משאירים כמו שהן |

```
input {
  beats { port => 5044 }        # Filebeat, Winlogbeat, Metricbeat ...
  http  { port => 8080 }        # test input for Step 5; delete this line when you no longer need it
}
output {
  elasticsearch {
    hosts => [ "${ECK_ES_HOSTS}" ]
    user => "${ECK_ES_USER}"
    password => "${ECK_ES_PASSWORD}"
    data_stream => "true"
    data_stream_dataset => "logstash"     # -> data stream logs-logstash-default
  }
}
```

מעתיקים את שלוש שורות ה-`${ECK_ES_...}` בדיוק. ‏Logstash מחליף אותן ב-pod בכתובת ובמשתמש ש-ECK יצר, כך ששום סיסמה לא נשמרת ב-Kibana. הדוגמאות של Elastic משתמשות גם ב-`${ECK_ES_SSL_CERTIFICATE_AUTHORITY}`, אבל ECK יוצר את המשתנה הזה רק כש-Elasticsearch משתמש ב-https. לא מוסיפים את השורה הזו: עם ה-cluster שלכם ב-plain http, ה-pipeline לא יעלה.

לוחצים **Create and deploy**. תוך כמה שניות Logstash מפעיל אותו:

```bash
kubectl -n ${ES_NS} logs ${CLUSTER}-ls-0 -c logstash | grep -iE 'pipeline started|error'
# expect: Pipeline started {"pipeline.id"=>"main"} and no errors
```

**משתמשי AD אחרים שצריכים לערוך pipelines** צריכים את ה-role ‏`logstash_admin`. מוסיפים אותו ב-role mapping שלהם ב-Kibana ‏(01 שלב 5.2), או יוצרים mapping חדש לקבוצה כמו `CN=Logstash-Admins,...`. למנהלים שממופים ל-`superuser` כבר יש אותו.

## שלב 5 — שליחת אירוע בדיקה

קלט הבדיקה ב-8080 מאפשר לבדוק את כל הדרך ל-Elasticsearch לפני שמגדירים שולח כלשהו.

```bash
kubectl -n ${ES_NS} port-forward pod/${CLUSTER}-ls-0 8080:8080 >/dev/null & PF=$!
sleep 3
curl -s -X POST "http://localhost:8080" -H 'Content-Type: application/json' \
  -d '{ "message": "hello from the logstash runbook" }'; echo    # prints: ok
kill $PF
sleep 5
curl -s -u "elastic:$ELASTIC_PW" \
  "http://${ES_IP}:9200/logs-logstash-default/_search?q=message:runbook&pretty" | grep -E '"value"|"message"'
# expect: "value" : 1 and your message
```

**חיבור שולח אמיתי.** בכל מכונה ששולחת, מפנים את Beats ל-Logstash במקום ל-Elasticsearch. ב-Filebeat, ב-`filebeat.yml`:

```yaml
output.logstash:
  hosts: ["<Logstash EXTERNAL-IP>:5044"]
# Comment out the whole output.elasticsearch section: Beats accept only one output.
```

ואז, באותה מכונה:

```bash
filebeat test output                                            # talks to <IP>:5044 ... OK
timeout 3 bash -c "</dev/tcp/<Logstash EXTERNAL-IP>/5044" && echo open   # if the test fails: is the port reachable?
```

‏Winlogbeat ו-Metricbeat משתמשים באותו בלוק `output.logstash`.

## שלב 6 — רואים את המידע ב-Kibana

1. פותחים את Kibana ועוברים ל-**Discover**.
2. פותחים את תפריט ה-data view (למעלה משמאל) ובוחרים **Create a data view**.
3. קוראים לו `logs-logstash`, מגדירים את ה-index pattern ל-`logs-logstash-*`, משאירים את `@timestamp` כשדה הזמן, ושומרים.
4. מגדירים את טווח הזמן ל-15 הדקות האחרונות. אירוע הבדיקה משלב 5 נמצא שם.

משתמשי AD רואים את המידע לפי ה-role mapping שלהם: ‏`viewer` ו-`editor` יכולים לקרוא אותו.

## שלב 7 — שינוי pipelines בהמשך

כל העבודה על pipelines נעשית ב-Kibana, תחת **Stack Management → Ingest → Logstash Pipelines**. ‏Logstash בודק שינויים כל 5 שניות ומחיל אותם בלי הפעלה מחדש. אם בטקסט החדש יש שגיאה, ה-log מראה אותה, ו-Logstash ממשיך להריץ את הגרסה הקודמת של אותו pipeline עד שמתקנים.

- **עריכת** pipeline: פותחים אותו, משנים, שומרים.
- **הוספת** pipeline: ‏**Create pipeline** עם ID חדש. בגלל ה-`["*"]` ב-`logstash.yaml`, ‏Logstash מריץ גם אותו. לכל pipeline צריכים להיות פורטי קלט משלו: שני pipelines לא יכולים להאזין שניהם ל-5044.
- **מחיקת** pipeline: ‏Logstash קודם מסיים את האירועים שכבר בתוכו, ואז עוצר אותו. שולחים לפורט שלו נכשלים אחר כך.

**פורט קלט חדש** דורש גם שינוי ב-`logstash.yaml`, כדי שה-LoadBalancer יעביר אותו. למשל, syslog על TCP ב-5514: שמים `syslog { port => 5514 }` ב-pipeline ב-Kibana, ואז מוסיפים את הפורט תחת `services` ← `beats` ← `ports` ועושים apply:

```yaml
        - name: syslog
          port: 5514
          targetPort: 5514
          protocol: TCP
```

קלט ה-syslog מאזין גם ל-UDP 5514, אבל ה-service הזה מעביר רק TCP. שינוי של service לא מפעיל את Logstash מחדש.

**Data stream אחד לכל מקור.** כל אירוע הולך ל-data stream ששמו בשדה `data_stream.dataset` שלו אם יש לו כזה, ול-`logs-logstash-default` אם אין. מגדירים את השדה בבלוק `filter` בין `input` ל-`output`:

```
filter {
  if [agent][type] == "winlogbeat" {
    mutate { add_field => { "[data_stream][dataset]" => "windows" } }   # -> logs-windows-default
  }
}
```

שמות של datasets חייבים להיות באותיות קטנות, בלי `-` ובלי רווחים.

**שמות indices.** המשתמש ש-ECK יצר ל-Logstash יכול לכתוב רק ל-`logs-*`, ‏`metrics-*`, ‏`traces-*`, ‏`synthetics-*`, ‏`logstash-*` ו-`ecs-logstash-*`. שומרים על השמות שלכם בתוך אלה, אחרת Elasticsearch דוחה את האירועים (403 ב-log של Logstash).

**יותר קיבולת.** ‏`count: 2` ב-`logstash.yaml` מוסיף pod שני עם דיסק משלו; הוא צריך עוד 1 CPU ו-2 GiB. שני ה-pods מריצים כל pipeline של Kibana, וה-LoadBalancer מפזר ביניהם את החיבורים של השולחים. קלט הבדיקה ב-8080 עובד לכל pod בנפרד, ולכן בשלב 5 ממשיכים להשתמש ב-`pod/${CLUSTER}-ls-0`.

## שלב 8 — בדיקות אחרונות

‏Logstash מוכן כשכל שמונה התיבות מסומנות.

- [ ] ‏`kubectl -n ${ES_NS} get logstash` מראה `HEALTH green`, ‏`AVAILABLE 1`, ‏`EXPECTED 1` ואותו `VERSION` כמו Elasticsearch
- [ ] ה-pod ‏`${CLUSTER}-ls-0` במצב `1/1 Running`, וה-PVC שלו `Bound` עם 10Gi
- [ ] ל-service ‏`${CLUSTER}-ls-beats` יש `EXTERNAL-IP`
- [ ] ‏Kibana מציג את ה-pipeline ‏`main` תחת **Logstash Pipelines**
- [ ] ה-log של Logstash מראה `Pipeline started` ל-`main` ובלי שגיאות
- [ ] אירוע הבדיקה נמצא ב-`logs-logstash-default`
- [ ] ‏Kibana Discover מראה אותו דרך ה-data view ‏`logs-logstash-*`
- [ ] שולח אמיתי (למשל Filebeat) מעביר אירועים, ו-`filebeat test output` עובר

```bash
kubectl -n ${ES_NS} get elasticsearch,kibana,logstash
kubectl -n ${ES_NS} get pod ${CLUSTER}-ls-0 -o wide
kubectl -n ${ES_NS} get pvc logstash-data-${CLUSTER}-ls-0
kubectl -n ${ES_NS} get svc ${CLUSTER}-ls-beats ${CLUSTER}-ls-api
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_data_stream/logs-logstash-default?pretty" | grep -E '"name"|"status"'
```

## שדרוג Logstash בהמשך

‏Logstash הולך אחרי גרסת ה-stack ומשודרג אחרון: מריצים את [03-upgrade.md](03-upgrade.md) עד הסוף (Elasticsearch ו-Kibana), ואז משדרגים את Logstash. עד אז, ‏Logstash 9.3.3 ממשיך לשלוח ל-cluster המשודרג. שדרוג ה-operator ב-03 מפעיל מחדש גם את ה-pod של Logstash פעם אחת, ועם Logstash יש 5 pods לחכות להם בשלב 3.4 של 03, לא 4. ה-pipelines נשארים ב-Kibana; אין שם מה לעשות מחדש.

**1. דוחפים את ה-image החדש.** במחשב ה-Windows, יחד עם שאר ה-images של השדרוג: ב-[windows-downloads.md](windows-downloads.md), הסעיף "images ו-chart לשדרוג" כולל את שורות ה-Logstash. ממחשב Linux במקום זה:

```bash
docker pull --platform linux/amd64 docker.elastic.co/logstash/logstash:${NEW_VERSION}
docker save -o logstash-${NEW_VERSION}.tar docker.elastic.co/logstash/logstash:${NEW_VERSION}
```

שמים את ה-`.tar` באותה תיקייה חדשה עם שאר ה-images החדשים; ‏`push-images.sh` בשלב 2.2 של 03 דוחף אותו יחד איתם, בתור `${HARBOR}/${PROJECT}/logstash:${NEW_VERSION}`.

**2. משנים את הגרסה ועושים apply**, אחרי שלב 5 של 03:

```bash
cp logstash.yaml logstash.yaml.before-upgrade
sed -i "s/9\.3\.3/${NEW_VERSION}/g" logstash.yaml
diff logstash.yaml.before-upgrade logstash.yaml    # exactly 2 lines changed: version: and image:
kubectl apply -f logstash.yaml
kubectl -n ${ES_NS} get logstash -w                # HEALTH green, VERSION = the new one; Ctrl+C
```

ה-pod עולה מחדש פעם אחת, והשולחים שולחים שוב את מה שלא הצליחו להעביר בינתיים.

## פתרון תקלות

```bash
kubectl -n elastic-system logs sts/elastic-operator --tail=100 | grep -i logstash
kubectl -n ${ES_NS} describe pod ${CLUSTER}-ls-0                     # Events at the bottom
kubectl -n ${ES_NS} logs ${CLUSTER}-ls-0 -c logstash --tail=100
```

| תסמין | סיבה סבירה | תיקון |
| --- | --- | --- |
| ‏`kubectl apply`: ‏"no matches for kind Logstash" | ה-CRD של Logstash חסר | בדיקה 3 ב"לפני שמתחילים"; ה-Helm chart של ה-operator מתקין אותו |
| `ImagePullBackOff` | ‏`logstash:${ES_VERSION}` לא נמצא ב-Harbor, או ש-`regcred` חסר | משווים את ה-image ב-`describe pod` ל-Harbor; דוחפים אותו (שלב 1) |
| ה-log מזכיר את הרישיון | הרישיון לא כולל ניהול pipelines | ‏`_license` צריך להחזיר `enterprise` ‏(בדיקה 2); עושים שוב את 01 שלב 2.3 |
| ה-log: שגיאות על `xpack.management.elasticsearch`; ‏`grep -cF '${ECK_ES_' logstash.yaml` מדפיס 0 | ה-heredoc רץ בלי הלוכסנים ההפוכים, וה-shell רוקן את שלושת המשתנים | מריצים שוב את שלב 2 בדיוק כפי שהוא כתוב |
| ‏`HEALTH` לא ירוק בשלב 2, אבל ה-pod ב-`Running` וב-log אין שגיאות | ‏Logstash אולי מחכה ל-pipeline הראשון שלו | יוצרים את ה-pipeline (שלב 4), ואז בודקים שוב |
| אין ב-Kibana פריט **Logstash Pipelines** | למשתמש ה-Kibana אין `logstash_admin`, או שהרישיון לא Enterprise | מתחברים כ-`elastic`; מוסיפים את ה-role ל-mapping של AD ‏(שלב 4) |
| ה-pipeline נשמר ב-Kibana, אבל ה-log אף פעם לא מראה `Pipeline started` | שגיאה בטקסט של ה-pipeline, או ש-Logstash לא יכול לקרוא את ה-pipelines | ה-log מציין את השורה או את השגיאה; מתקנים את ה-pipeline ב-Kibana ושומרים |
| ה-log: ‏"Cannot evaluate `${ECK_ES_SSL_CERTIFICATE_AUTHORITY}`" | שורת ה-CA הועתקה מדוגמה של Elastic; עם plain http אין CA | מוחקים ב-Kibana את שורת ה-`ssl_certificate_authorities`, שומרים |
| ה-log: ‏"Cannot evaluate" ל-`${...}` אחר | טעות בשם של משתנה ב-pipeline של Kibana | משתמשים בדיוק ב-`${ECK_ES_HOSTS}`, ‏`${ECK_ES_USER}`, ‏`${ECK_ES_PASSWORD}` |
| ה-log: ‏"Address already in use" | שני pipelines של Kibana מאזינים לאותו פורט | נותנים לכל pipeline פורט משלו |
| ה-log: ‏403, ‏"is unauthorized for user" | ה-pipeline כותב ל-index שמשתמש ה-ECK לא יכול לכתוב אליו | משתמשים בשם תחת `logs-*` או בשאר ה-patterns שבשלב 7 |
| ה-PVC נשאר `Pending` | ‏`STORAGE_CLASS` שגוי | ‏`kubectl get storageclass`; מוחקים את אובייקט ה-Logstash ואת ה-PVC, מתקנים את השם, ועושים apply שוב |
| ‏`EXTERNAL-IP` נשאר `<pending>` | ל-load balancer של Tanzu אין IP פנוי | שואלים את מנהל ה-vSphere / NSX; ‏`kubectl describe svc ${CLUSTER}-ls-beats` מראה את הסיבה |
| שולח לא מצליח להתחבר | firewall בין השולח ל-IP, ‏IP שגוי, או שהפורט מופיע ב-pipeline אבל לא ב-service | מהשולח: ‏`timeout 3 bash -c "</dev/tcp/<IP>/5044" && echo open`; משווים את הפורטים של ה-service לקלטים של ה-pipeline |
| אירועים מפסיקים להגיע; ה-log של Logstash אומר שהתור מלא | ‏Elasticsearch למטה או איטי מדי, ו-4 GB מחכים | מתקנים קודם את Elasticsearch ‏(`_cluster/health`); ‏Logstash מדביק את הפער לבד. כדי להחזיק יותר, מגדילים את **Queue max bytes** ב-Kibana ואת גודל ה-volume ב-`logstash.yaml`; ה-volume יכול לגדול אבל לא לקטון |

## הסרת Logstash

אי אפשר לבטל את שלבים 2 ו-3.

1. ‏`kubectl delete -f logstash.yaml`. ה-pod ושני ה-services נעלמים, וה-IP של ה-LoadBalancer משתחרר. השולחים מתחילים להיכשל, ולכן עוצרים אותם או מפנים אותם למקום אחר קודם.
2. הדיסק נשאר. מוחקים אותו רק כשהתור ריק, אחרת מאבדים את האירועים שעדיין בו: ‏`kubectl -n ${ES_NS} delete pvc logstash-data-${CLUSTER}-ls-0`.
3. ה-pipelines נשארים ב-Kibana, והמידע נשאר ב-Elasticsearch. מוחקים ב-Kibana את מה שלא צריך: את ה-pipelines תחת **Logstash Pipelines**, את המידע תחת **Stack Management → Index Management → Data Streams**.

## מקורות

- [Elastic: הגדרות ל-Logstash על ECK](https://www.elastic.co/docs/deploy-manage/deploy/cloud-on-k8s/configuration-logstash): המשתנים של `elasticsearchRefs`, ההרשאות של משתמש ה-Logstash (כולל `manage_logstash_pipelines`), ה-volume ‏`logstash-data`, ה-services
- [Elastic: ניהול pipelines מרכזי](https://www.elastic.co/docs/reference/logstash/logstash-centralized-pipeline-management): טופס ה-pipeline ב-Kibana והרישיון
- [Elastic: הגדרת ניהול pipelines מרכזי](https://www.elastic.co/docs/reference/logstash/configuring-centralized-pipelines): הגדרות ה-`xpack.management`, כללי ה-pipeline ID וה-wildcard ‏`*`
- [הקוד של ECK 3.3.2: ‏`env.go`](https://github.com/elastic/cloud-on-k8s/blob/v3.3.2/pkg/controller/logstash/env.go): משתנה ה-CA קיים רק כש-Elasticsearch משתמש ב-https
- [הקוד של ECK 3.3.2: ‏`config.go`](https://github.com/elastic/cloud-on-k8s/blob/v3.3.2/pkg/controller/logstash/config.go): ברירות המחדל של ה-API
- [ה-CRD של Logstash ב-ECK 3.3.2](https://github.com/elastic/cloud-on-k8s/blob/v3.3.2/config/crds/v1/resources/logstash.k8s.elastic.co_logstashes.yaml): ‏`manifests/logstash.yaml` נבדק מולו
- [Elastic: ה-release notes של Logstash](https://www.elastic.co/docs/release-notes/logstash)
