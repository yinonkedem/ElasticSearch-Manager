---
topic: שדרוג
---

# Runbook לשדרוג: ‏Elasticsearch 9.3.3 ← 9.5 ו-ECK 3.3.2 ← 3.5 ‏(Tanzu, ‏air-gapped)

נכתב ב-2026-12-02. גרסה מתעדכנת: ‏[Claude doc](https://claude.ai/artifact/5j6Zo67ix2njMQX6EP8zDJ).

## לפני שמתחילים

ה-runbook הזה משדרג את ה-cluster שבניתם לפי [01-deploy.md](01-deploy.md), בסדר קבוע: snapshot, ‏operator, ‏Elasticsearch, ואז Kibana. ה-cluster נשאר זמין כל הזמן. ‏Kibana לא זמין לדקה או שתיים בשלב 5.

| רכיב | מ- | ל- | השפעה |
| --- | --- | --- | --- |
| ה-operator של ECK | 3.3.2 | ה-3.5.x החדש ביותר | Rolling restart אחד של כל ה-pods של Elasticsearch ו-Kibana |
| Elasticsearch | 9.3.3 | ה-9.5.x החדש ביותר (לא 9.5.0–9.5.2) | Rolling restart שני, node אחד בכל פעם |
| Kibana | 9.3.3 | אותו 9.5.x כמו Elasticsearch | השבתה קצרה של Kibana |

**דלת בכיוון אחד:** מרגע שה-node הראשון רץ על 9.5, ‏Elasticsearch לא יכול לחזור ל-9.3. ה-snapshot של שלב 1 הוא הדרך היחידה חזרה.

**מגדירים את המשתנים האלה** ב-shell בשרת ה-Linux. משתמשים שוב ב-`HARBOR`, ‏`PROJECT`, ‏`ES_NS` ו-`CLUSTER` מ-runbook הפריסה; הערכים למטה מומצאים.

```bash
export HARBOR=harbor.example.local
export PROJECT=elastic-images
export ES_NS=elastic
export CLUSTER=es-prod
export OLD_VERSION=9.3.3
export NEW_VERSION=9.5.7                    # newest 9.5 patch on Elastic's download page
export ECK_NEW=3.5.0                        # newest 3.5 patch
export IMAGES_DIR=/data/elastic-images-9.5  # new, empty folder for the new files
export ES_IP=$(kubectl -n ${ES_NS} get svc ${CLUSTER}-es-http -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
export ELASTIC_PW=$(kubectl -n ${ES_NS} get secret ${CLUSTER}-es-elastic-user -o go-template='{{.data.elastic | base64decode}}')
```

עובדים בתיקייה שמחזיקה את `elasticsearch.yaml` ואת `kibana.yaml` מ-runbook הפריסה, ומעתיקים קודם את שני הקבצים: ‏`cp elasticsearch.yaml elasticsearch.yaml.9.3.3; cp kibana.yaml kibana.yaml.9.3.3`.

**בדיקות מהירות**

```bash
# 1. Health must be green, with 3 nodes
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cluster/health?pretty" | grep -E '"status"|number_of_nodes'

# 2. Disk use below 85% on every node (the point where Elasticsearch stops placing shards)
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cat/allocation?v&h=node,disk.percent"

# 3. No critical deprecation issues
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_migration/deprecations?pretty" | grep -c '"level" : "critical"'   # expect 0

# 4. kubectl must be close to the cluster version (1.31-1.33 for your 1.32 cluster)
kubectl version
```

כדאי גם לעבור על ה-release notes של ECK 3.4 ו-3.5, ושל Elasticsearch ו-Kibana 9.4 ו-9.5, ולחפש כל מה שנוגע בהגדרות שלכם: ‏AD, ‏`semantic_text`, ‏inference endpoints או הגדרות plain-http. מתכננים את העבודה לשעה שקטה.

## שלב 1 — צילום snapshot

‏Snapshot הוא עותק של כל ה-indices, הגדרות ה-cluster ומודל ה-E5 השמור, שנשמר מחוץ ל-cluster. אם השדרוג נכשל, משחזרים אותו לתוך cluster ‏9.3.3 חדש. ‏Elasticsearch צריך מקום לכתוב אליו, שנקרא repository; בוחרים את האפשרות שמתאימה לאחסון שיש לכם. ההגדרה משנה את `elasticsearch.yaml` פעם אחת, מה שעולה עכשיו rolling restart נוסף אחד, וה-repository נשאר אחר כך לגיבויים קבועים.

**1.1 אפשרות A — שיתוף NFS.** צריך export של NFS שכל ה-worker nodes יכולים לעשות לו mount (ה-nodes צריכים NFS client) ושמשתמש עם ID ‏1000 יכול לכתוב אליו, למשל עם אפשרויות ה-export ‏`all_squash,anonuid=1000,anongid=1000`. ב-`elasticsearch.yaml`, מוסיפים את ארבעת החלקים המסומנים:

```yaml
    config:
      ingest.geoip.downloader.enabled: false
      path.repo: ["/mnt/snapshots"]                       # (1) add
      xpack.security.authc.realms.active_directory.ad1:
      ...
        containers:
        - name: elasticsearch
          volumeMounts:                                  # (2) add, under the elasticsearch container
          - name: snapshots
            mountPath: /mnt/snapshots
          resources:
          ...
        volumes:                                         # (3) add, at the same level as containers:
        - name: snapshots
          nfs:
            server: nfs.example.local                    # (4) your NFS server
            path: /exports/es-snapshots                  #     and export path
```

אחר כך רושמים את ה-repository (אחרי 1.3):

```bash
curl -s -u "elastic:$ELASTIC_PW" -X PUT "http://${ES_IP}:9200/_snapshot/backup" -H 'Content-Type: application/json' \
  -d "{ \"type\": \"fs\", \"settings\": { \"location\": \"/mnt/snapshots/${CLUSTER}\" } }"
```

**1.2 אפשרות B — אחסון תואם S3** (למשל MinIO). צריך את הכתובת שלו, bucket ו-access key. המפתחות נכנסים ל-keystore דרך secret; הכתובת נכנסת ל-`elasticsearch.yaml`.

```bash
read -r  -p 'S3 access key: ' S3_KEY
read -rs -p 'S3 secret key: ' S3_SECRET; echo
kubectl -n ${ES_NS} create secret generic snapshot-s3 \
  --from-literal=s3.client.default.access_key="$S3_KEY" \
  --from-literal=s3.client.default.secret_key="$S3_SECRET"
unset S3_SECRET
```

```yaml
  secureSettings:
  - secretName: ad-bind-password
  - secretName: snapshot-s3                              # (1) add
  ...
    config:
      ingest.geoip.downloader.enabled: false
      s3.client.default.endpoint: "http://minio.example.local:9000"   # (2) add: your address, with http:// or https://
      s3.client.default.path_style_access: true                       #     add
```

אחר כך רושמים את ה-repository (אחרי 1.3):

```bash
curl -s -u "elastic:$ELASTIC_PW" -X PUT "http://${ES_IP}:9200/_snapshot/backup" -H 'Content-Type: application/json' \
  -d '{ "type": "s3", "settings": { "bucket": "es-snapshots" } }'
```

**1.3 ‏Apply, רישום, בדיקה.** עושים apply לקובץ הערוך, מחכים לירוק, מריצים את פקודת הרישום של האפשרות שלכם, ואז נותנים ל-Elasticsearch לבדוק את ה-repository מכל node:

```bash
kubectl apply -f elasticsearch.yaml
kubectl -n ${ES_NS} get elasticsearch -w          # rolling restart; wait for green; Ctrl+C
# ... register command from 1.1 or 1.2 ...
curl -s -u "elastic:$ELASTIC_PW" -X POST "http://${ES_IP}:9200/_snapshot/backup/_verify?pretty"   # lists all 3 nodes
```

**1.4 מצלמים את ה-snapshot ובודקים אותו.** ‏`include_global_state` שומר גם את הגדרות ה-cluster, את ה-role mappings ואת מודל ה-E5.

```bash
curl -s -u "elastic:$ELASTIC_PW" -X PUT \
  "http://${ES_IP}:9200/_snapshot/backup/pre-upgrade-${OLD_VERSION}?wait_for_completion=true" \
  -H 'Content-Type: application/json' -d '{ "indices": "*", "include_global_state": true }' | head -c 400; echo

curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_snapshot/backup/pre-upgrade-${OLD_VERSION}?pretty" | grep '"state"'
# expect: "state" : "SUCCESS"
```

לא ממשיכים עד שהמצב הוא `SUCCESS`.

**1.5 אופציונלי: snapshots יומיים מעכשיו.** מדיניות אחת שומרת שבועיים של snapshots יומיים:

```bash
curl -s -u "elastic:$ELASTIC_PW" -X PUT "http://${ES_IP}:9200/_slm/policy/daily" -H 'Content-Type: application/json' -d '{
  "schedule": "0 30 1 * * ?",
  "name": "<daily-{now/d}>",
  "repository": "backup",
  "config": { "include_global_state": true },
  "retention": { "expire_after": "14d", "min_count": 5, "max_count": 30 }
}'
```

## שלב 2 — מכניסים את ה-images וה-chart החדשים ל-Harbor

באותה דרך כמו שלב 1 של runbook הפריסה, עם ארבעה קבצים חדשים בתיקייה חדשה, כדי שה-images הישנים לא יידחפו שוב.

**2.1 במחשב עם גישה לאינטרנט**

```bash
export NEW_VERSION=9.5.7 ECK_NEW=3.5.0          # same values as "Before you start"
docker pull --platform linux/amd64 docker.elastic.co/elasticsearch/elasticsearch:${NEW_VERSION}
docker pull --platform linux/amd64 docker.elastic.co/kibana/kibana:${NEW_VERSION}
docker pull --platform linux/amd64 docker.elastic.co/eck/eck-operator:${ECK_NEW}
docker save -o elasticsearch-${NEW_VERSION}.tar docker.elastic.co/elasticsearch/elasticsearch:${NEW_VERSION}
docker save -o kibana-${NEW_VERSION}.tar        docker.elastic.co/kibana/kibana:${NEW_VERSION}
docker save -o eck-operator-${ECK_NEW}.tar       docker.elastic.co/eck/eck-operator:${ECK_NEW}
helm repo add elastic https://helm.elastic.co && helm repo update
helm pull elastic/eck-operator --version ${ECK_NEW}      # -> eck-operator-3.5.0.tgz
```

מעבירים את 3 קבצי ה-`.tar` ואת ה-`.tgz` לתוך ה-air gap, ל-`${IMAGES_DIR}` בשרת ה-Linux.

**2.2 בשרת ה-Linux**

```bash
ls -lh ${IMAGES_DIR}            # 3 .tar + eck-operator-${ECK_NEW}.tgz
bash scripts/push-images.sh     # reads IMAGES_DIR
```

**בדיקה:** הסקריפט מסתיים ברשימה של `${HARBOR}/${PROJECT}/elasticsearch:${NEW_VERSION}`, ‏`kibana:${NEW_VERSION}` ו-`eck-operator:${ECK_NEW}`. ב-Harbor, ה-tags הישנים 9.3.3 ו-3.3.2 נשארים ליד החדשים; שומרים אותם עד שהשדרוג מסתיים.

## שלב 3 — שדרוג ה-operator של ECK

‏Helm מחליף את ה-operator ומעדכן את ה-CRDs באותו שלב. ה-operator החדש מעביר אז כל pod של Elasticsearch ו-Kibana הפעלה מחדש אחת, אחד בכל פעם, על אותה גרסה 9.3.3; ‏ECK 3.4 ומעלה מפעיל מחדש pods מנוהלים בשדרוג, ובדרך ל-3.5 עוברים דרך 3.4.

**3.1 השוואה להתקנה המקורית.** השדרוג צריך לחזור על אותן הגדרות; זה מראה מה הן היו:

```bash
helm list -n elastic-system                         # elastic-operator, chart eck-operator-3.3.2
helm get values elastic-operator -n elastic-system  # the --set values used at install
```

**3.2 שדרוג.** אותם דגלי `--set` כמו בהתקנה, רק ה-tag וקובץ ה-chart משתנים. לא משתמשים ב-`--reuse-values`: אז Helm עלול לפספס הגדרות שחדשות ב-chart של 3.5.

```bash
helm upgrade elastic-operator ${IMAGES_DIR}/eck-operator-${ECK_NEW}.tgz -n elastic-system \
  --set image.repository=${HARBOR}/${PROJECT}/eck-operator \
  --set image.tag=${ECK_NEW} \
  --set 'imagePullSecrets[0].name=regcred' \
  --set config.containerRegistry=${HARBOR} \
  --set config.containerRepository=${PROJECT} \
  --set telemetry.disabled=true \
  --wait --timeout 5m
```

**3.3 בדיקת ה-operator**

```bash
kubectl -n elastic-system get sts elastic-operator -o jsonpath='{.spec.template.spec.containers[0].image}'; echo   # ...eck-operator:3.5.0
kubectl -n elastic-system get pods                                     # elastic-operator-0  1/1  Running
kubectl -n elastic-system logs sts/elastic-operator | grep -i error    # expect nothing
```

**3.4 מחכים שההפעלה מחדש תסתיים.** ה-pods עולים מחדש אחד אחרי השני; ה-cluster נהיה צהוב כשאחד מהם למטה, וחוזר לירוק.

```bash
kubectl -n ${ES_NS} get pods -w                    # each pod's AGE resets in turn; Ctrl+C when all 4 are Running
kubectl -n ${ES_NS} get elasticsearch,kibana       # HEALTH green, PHASE Ready, VERSION still 9.3.3
```

לא מתחילים את שלב 4 עד ש-Elasticsearch ירוק ו-`Ready`. שני rolling restarts אחד על השני קשה לעקוב אחריהם.

## שלב 4 — שדרוג Elasticsearch

משנים ערך אחד ב-`elasticsearch.yaml`; ‏ECK עושה את השאר. הוא משדרג node אחד בכל פעם ומחכה שה-cluster יתאושש לפני שהוא לוקח את הבא, כך שחיפושים וכתיבה ממשיכים לעבוד. במהלך השדרוג ה-cluster יכול להישאר צהוב לזמן מה: עותקים של shards שנמצאים על node משודרג לא יכולים לשבת על node שעדיין רץ על 9.3.3. זה מסתדר כשה-node האחרון מסתיים.

**4.1 שינוי הגרסה.** הגרסה מופיעה גם בשורת `version:` וגם בשורת `image:`.

```bash
cp elasticsearch.yaml elasticsearch.yaml.before-upgrade   # includes the Step 1 changes
sed -i "s/9\.3\.3/${NEW_VERSION}/g" elasticsearch.yaml
diff elasticsearch.yaml.before-upgrade elasticsearch.yaml  # exactly 2 lines changed: version: and image:
```

**4.2 ‏Apply ומעקב**

```bash
kubectl apply -f elasticsearch.yaml
kubectl -n ${ES_NS} get elasticsearch -w          # PHASE ApplyingChanges ... Ready; VERSION moves to the new one at the end
```

בטרמינל שני אפשר לעקוב node אחרי node:

```bash
watch -n 10 "curl -s -u elastic:$ELASTIC_PW 'http://${ES_IP}:9200/_cat/nodes?h=name,version,master'"
```

**4.3 מסתיים כש:** כל 3 ה-nodes מראים את הגרסה החדשה, התקינות ירוקה, ו-`PHASE` הוא `Ready`:

```bash
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cat/nodes?v&h=name,version,node.role,master"
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cluster/health?pretty" | grep '"status"'
```

## שלב 5 — שדרוג Kibana

מתחילים רק אחרי ששלב 4 הסתיים: ‏Kibana אף פעם לא יכול להיות חדש יותר מ-Elasticsearch. ‏ECK עוצר את ה-Kibana הישן לפני שהוא מפעיל את החדש, כי שתי גרסאות של Kibana לא יכולות לחלוק cluster אחד, ולכן Kibana לא זמין לדקה או שתיים. בעלייה הראשונה, ה-Kibana החדש מעדכן את ה-saved objects שלו (dashboards, הגדרות) לפורמט החדש.

```bash
cp kibana.yaml kibana.yaml.before-upgrade
sed -i "s/9\.3\.3/${NEW_VERSION}/g" kibana.yaml
diff kibana.yaml.before-upgrade kibana.yaml        # exactly 2 lines changed: version: and image:

kubectl apply -f kibana.yaml
kubectl -n ${ES_NS} get kibana -w                  # HEALTH green, VERSION = the new one; Ctrl+C
kubectl -n ${ES_NS} logs deploy/${CLUSTER}-kb -f   # optional: follow the start-up; "Kibana is now available"
```

אחר כך פותחים את Kibana בדפדפן ומתחברים פעם אחת עם חשבון AD ופעם אחת כ-`elastic`.

## שלב 6 — בדיקות אחרונות

השדרוג הסתיים כשכל שמונה התיבות מסומנות.

- [ ] ה-operator רץ על `eck-operator:${ECK_NEW}`
- [ ] ‏`kubectl get elasticsearch` מראה `HEALTH green`, ‏`NODES 3`, ‏`VERSION ${NEW_VERSION}`, ‏`PHASE Ready`
- [ ] ‏`_cat/nodes` מראה את הגרסה החדשה בכל 3 ה-nodes
- [ ] ‏`kubectl get kibana` מראה `HEALTH green` ואת הגרסה החדשה
- [ ] משתמשי AD ו-`elastic` יכולים להתחבר ל-Kibana
- [ ] מודל ה-E5 במצב `started` ומחזיר embedding
- [ ] ה-endpoint ‏`nomic` מחזיר embedding (אם הגדרתם אותו)
- [ ] חיפוש סמנטי על `docs-e5` (ו-`docs-nomic`) עדיין מחזיר תוצאות

```bash
kubectl -n elastic-system get sts elastic-operator -o jsonpath='{.spec.template.spec.containers[0].image}'; echo
kubectl -n ${ES_NS} get elasticsearch,kibana
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cat/nodes?v&h=name,version,master"

# E5
curl -s -u "elastic:$ELASTIC_PW" \
  "http://${ES_IP}:9200/_ml/trained_models/.multilingual-e5-small_linux-x86_64/_stats?pretty" | grep '"state"'
curl -s -u "elastic:$ELASTIC_PW" -X POST "http://${ES_IP}:9200/_inference/text_embedding/e5" \
  -H 'Content-Type: application/json' -d '{ "input": "hello world" }' | head -c 200; echo

# nomic
curl -s -u "elastic:$ELASTIC_PW" -X POST "http://${ES_IP}:9200/_inference/text_embedding/nomic" \
  -H 'Content-Type: application/json' -d '{ "input": "hello world" }' | head -c 200; echo

# semantic search still works
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/docs-e5/_search?pretty" -H 'Content-Type: application/json' \
  -d '{ "query": { "semantic": { "field": "content", "query": "how do I run search on k8s?" } } }' | grep -m1 '"total"' -A2
```

**אחר כך:** מצלמים snapshot חדש, למשל `post-upgrade-${NEW_VERSION}`, כדי שנקודת השחזור האחרונה תתאים לגרסה שרצה. מחליפים את `9.3.3` בגרסה החדשה בעותקים שלכם של המשתנים של runbook הפריסה. ה-images הישנים יכולים להישאר ב-Harbor עד שאתם בטוחים שלא תצטרכו אותם.

## פתרון תקלות

```bash
kubectl -n elastic-system logs sts/elastic-operator --tail=100
kubectl -n ${ES_NS} get elasticsearch ${CLUSTER} -o jsonpath='{.status}'; echo     # what ECK is waiting for
kubectl -n ${ES_NS} describe pod ${CLUSTER}-es-default-0                         # Events at the bottom
kubectl -n ${ES_NS} logs ${CLUSTER}-es-default-0 -c elasticsearch --tail=100
```

| תסמין | סיבה סבירה | תיקון |
| --- | --- | --- |
| ‏`_verify` ב-1.3 נכשל | NFS: השיתוף לא mounted או שמשתמש 1000 לא יכול לכתוב אליו. ‏S3: כתובת, מפתחות או bucket שגויים | NFS: בודקים את אפשרויות ה-export ושה-`/mnt/snapshots` קיים ב-pod. ‏S3: בודקים את `s3.client.default.endpoint` ואת ה-secret ‏`snapshot-s3` |
| Pods תקועים ב-`ContainerCreating` אחרי 1.3 ‏(NFS) | ה-node לא מצליח לעשות mount לשיתוף ה-NFS | ‏`kubectl describe pod` מראה את שגיאת ה-mount; מתקנים את ה-export או את ה-NFS client של ה-node, או משתמשים באפשרות B |
| ‏`helm upgrade` נכשל | נתיב chart שגוי, או ערך `--set` ששונה מההתקנה | ‏`helm history elastic-operator -n elastic-system`; משווים ל-`helm get values` מ-3.1 ומנסים שוב |
| ה-pod של ה-operator ב-`ImagePullBackOff` | ‏`eck-operator:${ECK_NEW}` לא נמצא ב-Harbor, או טעות ב-tag | בודקים את Harbor; מתקנים את ה-tag ומריצים שוב את `helm upgrade` |
| ‏`ImagePullBackOff` ב-pod של Elasticsearch או Kibana | ה-image החדש לא נמצא ב-Harbor בשם הזה | משווים את ה-image ב-`describe pod` ל-Harbor; דוחפים אותו (שלב 2); ה-pod מנסה שוב לבד |
| ‏`PHASE` נשאר `ApplyingChanges` הרבה זמן | ‏ECK מחכה לירוק לפני ה-node הבא; ה-shards עדיין מתאוששים | ‏`_cluster/health`; ‏`_cat/recovery?active_only=true&v`. מחכים כל עוד ה-recoveries מתקדמים |
| צהוב עם shards לא מוקצים אחרי שכל ה-nodes שודרגו | shard לא יכול להיות מוקצה | ‏`curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cluster/allocation/explain?pretty"` מסביר למה |
| Pod חדש קורס (`CrashLoopBackOff`) | הגרסה החדשה כבר לא מקבלת הגדרה שב-`elasticsearch.yaml` | ה-log של ה-pod מציין אותה; מתקנים אותה ב-`elasticsearch.yaml` ועושים apply. לא חוזרים ל-9.3.3 על ה-node הזה |
| ‏Kibana נשאר לא תקין אחרי שלב 5 | ‏Kibana חדש יותר מ-Elasticsearch, או שה-migration של ה-saved objects נכשל | מסיימים קודם את שלב 4; קוראים ב-log של Kibana את שגיאת ה-migration |
| ‏E5 לא `started` אחרי השדרוג | אין מספיק זיכרון ל-ML, או שה-deployment לא הופעל מחדש | בודקים את `_ml/trained_models/_stats` ואת פתרון התקלות ב-[02-semantic-search-e5-nomic.md](02-semantic-search-e5-nomic.md) |

## אם משהו משתבש

מה שאפשר לבטל תלוי בשלב שבו נמצאים.

| איפה | אפשר לחזור? | איך |
| --- | --- | --- |
| שלב 1 או 2 | כן, שום דבר לא השתנה | עוצרים כאן |
| שלב 3 ‏(operator) | כן | ‏`helm rollback elastic-operator <revision> -n elastic-system` ‏(ה-revision מ-`helm history`). ה-pods עולים מחדש פעם נוספת |
| שלב 4, אחרי שה-node הראשון רץ על הגרסה החדשה | לא | ‏Elasticsearch לא יכול להוריד גרסה של nodes. מתקנים את הסיבה ומסיימים את השדרוג (פתרון תקלות) |
| אסון במהלך שלב 4 או אחריו | רק בשחזור | בונים cluster ‏9.3.3 חדש עם runbook הפריסה (שם `CLUSTER` חדש, כדי שלא ייעשה שימוש חוזר בדיסקים ישנים), רושמים את אותו repository, ומשחזרים את `pre-upgrade-9.3.3` |

פקודת השחזור לשורה האחרונה, מריצים אותה מול ה-cluster החדש:

```bash
curl -s -u "elastic:$ELASTIC_PW" -X POST \
  "http://${ES_IP}:9200/_snapshot/backup/pre-upgrade-9.3.3/_restore?wait_for_completion=true" \
  -H 'Content-Type: application/json' -d '{ "indices": "*", "include_global_state": true }'
```

מידע שנכתב אחרי ה-snapshot לא נמצא בו. אם יש סיכוי שתצטרכו שחזור, משהים את הכתיבה, או מתכננים לשלוח אותה שוב.

## מקורות

- [Elastic: שדרוג ECK](https://www.elastic.co/docs/deploy-manage/upgrade/orchestrator/upgrade-cloud-on-k8s)
- [Elastic: הגרסאות הנתמכות של ECK](https://www.elastic.co/docs/deploy-manage/deploy/cloud-on-k8s)
- [Elastic: ה-release notes של ECK](https://www.elastic.co/docs/release-notes/cloud-on-k8s)
- [Elastic: הכנה לשדרוג](https://www.elastic.co/docs/deploy-manage/upgrade/prepare-to-upgrade)
- [Elastic: שדרוג Elasticsearch](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/elasticsearch)
- [Elastic: ‏Snapshots ב-ECK](https://www.elastic.co/docs/deploy-manage/tools/snapshot-and-restore/cloud-on-k8s)
- [Elastic: ‏S3 repository](https://www.elastic.co/docs/deploy-manage/tools/snapshot-and-restore/s3-repository)
- [הפורום של Elastic: להימנע מ-9.5.0–9.5.2](https://discuss.elastic.co/t/release-version-dates/390130)
