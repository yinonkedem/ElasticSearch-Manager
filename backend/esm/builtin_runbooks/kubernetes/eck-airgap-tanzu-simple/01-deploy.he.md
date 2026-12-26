---
topic: פריסת cluster
---

# Runbook פשוט: ‏Elasticsearch 9.3.3 על ECK 3.3.2 ‏(Tanzu, ‏air-gapped)

נכתב ב-2026-11-30. גרסה מתעדכנת: ‏[Claude doc](https://claude.ai/artifact/NGMDRpKezdxeG5UKbotkEM).

## לפני שמתחילים

ה-runbook הזה בונה cluster אחד של Elasticsearch עם 3 pods, שלכל אחד מהם יש את כל ה-roles ‏(master, ‏data, ‏ingest, ‏ml, ‏transform), ועוד Kibana אחד. המשתמשים מגיעים לשניהם ב-`http://` רגיל דרך כתובות IP של LoadBalancer, ומתחברים עם חשבונות ה-Active Directory שלהם.

**מגדירים את המשתנים האלה פעם אחת** ב-shell בשרת ה-Linux שיש בו את ה-images ואת `kubectl`. כל בלוק בהמשך משתמש בהם. הערכים שמוצגים מומצאים; מחליפים אותם בשלכם (או משתמשים ב-[`scripts/env.example.sh`](scripts/env.example.sh)).

```bash
export HARBOR=harbor.example.local          # Harbor address
export PROJECT=elastic-images               # your existing Harbor project
export IMAGES_DIR=/data/elastic-images      # folder with the image .tar files and eck-operator-3.3.2.tgz
export ES_VERSION=9.3.3
export ES_NS=elastic                        # namespace for Elasticsearch and Kibana
export CLUSTER=es-prod                      # name of the cluster
export STORAGE_CLASS=vsan-default-policy    # from: kubectl get storageclass
export AD_DOMAIN=corp.example.com
export AD_DC=dc1.corp.example.com           # domain controller name or IP
export AD_BIND_DN='svc-elastic@corp.example.com'   # AD service account
```

**שבע בדיקות מהירות**

1. **גרסת kubectl.** ה-client שלכם הוא 1.19.1 וה-cluster הוא 1.32. ‏kubectl נתמך רק במרחק גרסת minor אחת מהשרת, ולכן קודם משיגים kubectl ‏1.31–1.33. ב-vSphere with Tanzu, מורידים אותו מהדף *Kubernetes CLI Tools* של ה-Supervisor. מריצים גם `helm version`: צריך Helm 3.
2. **הקבצים נמצאים.**
   ```bash
   ls -lh ${IMAGES_DIR}      # 3 image archives (.tar or .tar.gz) + eck-operator-3.3.2.tgz
   ```
3. **ה-LoadBalancer עובד.** ב-Tanzu, ה-load balancer בדרך כלל רץ מחוץ ל-cluster ‏(NSX, ‏NSX Advanced Load Balancer/Avi או HAProxy), ולכן לא תראו את ה-pods שלו. צריך רק לדעת שהוא מחלק כתובות IP. אם service כלשהו למטה מראה IP תחת `EXTERNAL-IP`, הוא עובד.
   ```bash
   kubectl get svc -A | grep LoadBalancer
   ```
4. **אחסון.** בוחרים את ה-StorageClass ל-`STORAGE_CLASS`.
   ```bash
   kubectl get storageclass
   ```
5. **קיבולת.** כל אחד מ-3 ה-workers צריך מקום ל-pod אחד של Elasticsearch ‏(2 CPU, ‏6 GiB). אחד מהם צריך גם 2 GiB ל-Kibana.
   ```bash
   kubectl describe nodes | grep -A6 Allocatable
   ```
6. **שאריות ישנות.** release ישן של ECK חייב להיות מוסר. ‏CRDs שנשארו הם בסדר; שלב 2 מטפל בהם.
   ```bash
   helm list -A | grep -i elastic                 # should print nothing
   kubectl get crd | grep k8s.elastic.co           # may list old CRDs
   ```
7. **Active Directory.** צריך את קובץ רישיון ה-Enterprise, את הסיסמה של חשבון השירות ב-AD, ואת ה-DNs של קבוצות ה-AD למנהלים ולמשתמשים לקריאה בלבד. רשת ה-cluster צריכה להגיע ל-domain controller ב-TCP 389.

**הערת אבטחה:** עם `http://` ו-`ldap://` רגילים, סיסמאות המשתמשים עוברות ברשת בלי הצפנה, בדיוק כמו בהתקנה הישנה שלכם. ‏ECK עדיין מצפין אוטומטית את התעבורה בין ה-pods של Elasticsearch; אתם לא מנהלים שום certificate.

## שלב 1 — דחיפת ה-images ל-Harbor

סקריפט אחד טוען כל ארכיון image ב-`${IMAGES_DIR}`, נותן לו שם חדש בתוך ה-project היחיד שלכם ב-Harbor ודוחף אותו. ה-Helm chart ‏(`.tgz`) נשאר בתיקייה; שלב 2 מתקין אותו משם.

| ה-image שנטען | נדחף ל-Harbor בתור |
| --- | --- |
| `docker.elastic.co/eck/eck-operator:3.3.2` | `${HARBOR}/${PROJECT}/eck-operator:3.3.2` |
| `docker.elastic.co/elasticsearch/elasticsearch:9.3.3` | `${HARBOR}/${PROJECT}/elasticsearch:9.3.3` |
| `docker.elastic.co/kibana/kibana:9.3.3` | `${HARBOR}/${PROJECT}/kibana:9.3.3` |

מריצים את [`scripts/push-images.sh`](scripts/push-images.sh) עם `bash scripts/push-images.sh`. הוא מבקש את פרטי ההתחברות ל-Harbor פעם אחת.

```bash
#!/usr/bin/env bash
# Load every image archive in IMAGES_DIR, retag it into ONE Harbor project, push it.
# Only *.tar and *.tar.gz are loaded, so the Helm chart (eck-operator-3.3.2.tgz) is left alone.
set -euo pipefail
: "${HARBOR:?export HARBOR first}"
: "${PROJECT:?export PROJECT first}"
: "${IMAGES_DIR:?export IMAGES_DIR first}"

docker login "$HARBOR"

shopt -s nullglob
files=("$IMAGES_DIR"/*.tar "$IMAGES_DIR"/*.tar.gz)
if [ ${#files[@]} -eq 0 ]; then echo "No .tar or .tar.gz files in $IMAGES_DIR" >&2; exit 1; fi

pushed=()
for f in "${files[@]}"; do
  echo "== Loading $f"
  out=$(docker load -i "$f"); echo "$out"
  imgs=$(printf '%s\n' "$out" | sed -n 's/^Loaded image: //p')
  if [ -z "$imgs" ]; then
    echo "WARNING: $f has no image name:tag inside (saved by ID). Tag and push it by hand." >&2
    continue
  fi
  for img in $imgs; do
    target="$HARBOR/$PROJECT/${img##*/}"      # keep only the last part: name:tag
    docker tag "$img" "$target"
    docker push "$target"
    pushed+=("$target")
  done
done

echo; echo "== Pushed to Harbor:"; printf '   %s\n' "${pushed[@]}"
```

**בדיקה:** הסקריפט מסתיים ברשימה של בדיוק 3 היעדים שבטבלה. בממשק של Harbor, ה-project מראה 3 repositories: ‏`eck-operator`, ‏`elasticsearch` ו-`kibana`.

## שלב 2 — התקנת ה-operator של ECK

‏Helm מתקין את ה-operator מקובץ ה-chart שבתיקייה ומפנה אותו ל-project שלכם ב-Harbor, כך שכל image של Elastic מגיע משם. לא צריך values file.

**2.1 ‏Namespaces**

‏Clusters של Tanzu על Kubernetes 1.26 ומעלה דוחים כברירת מחדל pods שמפרים את רמת ה-pod security ‏"restricted". ‏`baseline` מספיק ל-operator. ‏Elasticsearch צריך `privileged` בשביל ה-init container הקטן שלו שמגדיר את `vm.max_map_count` על ה-node.

```bash
kubectl create namespace elastic-system
kubectl create namespace ${ES_NS}
kubectl label ns elastic-system pod-security.kubernetes.io/enforce=baseline --overwrite
kubectl label ns ${ES_NS} pod-security.kubernetes.io/enforce=privileged --overwrite
```

**2.2 ‏Pull secret ל-Harbor**

‏Kubernetes מושך מה-project הפרטי שלכם עם משתמש של Harbor. משתמשים בחשבון שהסיסמה שלו לא פגה: אם היא משתנה, pods חדשים לא יכולים למשוך עד שיוצרים מחדש את `regcred`.

```bash
read -r  -p 'Harbor user for Kubernetes pulls: ' HARBOR_USER
read -rs -p 'Password: ' HARBOR_PW; echo
for ns in elastic-system ${ES_NS}; do
  kubectl -n $ns create secret docker-registry regcred \
    --docker-server=${HARBOR} --docker-username="$HARBOR_USER" --docker-password="$HARBOR_PW"
done
unset HARBOR_PW
```

**2.3 רישיון**

ההתחברות עם Active Directory דורשת את רישיון ה-Enterprise. ‏ECK מוצא אותו לפי ה-label הזה ונותן אותו לכל cluster שהוא מנהל.

```bash
kubectl -n elastic-system create secret generic eck-license --from-file=license.json=/path/to/license.json
kubectl -n elastic-system label secret eck-license license.k8s.elastic.co/scope=operator
```

**2.4 התקנה**

```bash
helm install elastic-operator ${IMAGES_DIR}/eck-operator-3.3.2.tgz -n elastic-system \
  --set image.repository=${HARBOR}/${PROJECT}/eck-operator \
  --set image.tag=3.3.2 \
  --set 'imagePullSecrets[0].name=regcred' \
  --set config.containerRegistry=${HARBOR} \
  --set config.containerRepository=${PROJECT} \
  --set telemetry.disabled=true \
  --wait --timeout 5m
```

אם Helm נעצר עם **"invalid ownership metadata"**, ה-CRDs מההתקנה הישנה עדיין שם. מעבירים אותם ל-release החדש, ואז מריצים שוב את אותו `helm install`:

```bash
for crd in $(kubectl get crd -o name | grep k8s.elastic.co); do
  kubectl label "$crd" app.kubernetes.io/managed-by=Helm --overwrite
  kubectl annotate "$crd" meta.helm.sh/release-name=elastic-operator \
    meta.helm.sh/release-namespace=elastic-system --overwrite
done
```

**בדיקה:**

```bash
kubectl -n elastic-system get pods                                   # elastic-operator-0   1/1   Running
kubectl -n elastic-system logs sts/elastic-operator | grep -i error  # expect nothing
```

## שלב 3 — פריסת Elasticsearch

הבלוק ב-3.2 כותב את `elasticsearch.yaml` עם המשתנים שלכם כבר בפנים, ואז עושה לו apply. שומרים את הקובץ: הוא התיעוד שלכם של הפריסה. אותו תוכן נמצא ב-[`manifests/elasticsearch.yaml`](manifests/elasticsearch.yaml) כתבנית ל-`envsubst`.

**3.1 הסיסמה של חשבון השירות ב-AD**

‏Elasticsearch שומר אותה ב-keystore שלו, אף פעם לא ב-YAML.

```bash
read -rs -p 'AD service account password: ' AD_BIND_PW; echo
kubectl -n ${ES_NS} create secret generic ad-bind-password \
  --from-literal=xpack.security.authc.realms.active_directory.ad1.secure_bind_password="$AD_BIND_PW"
unset AD_BIND_PW
```

**3.2 כתיבת ה-manifest ו-apply**

```bash
cat > elasticsearch.yaml <<EOF
apiVersion: elasticsearch.k8s.elastic.co/v1
kind: Elasticsearch
metadata:
  name: ${CLUSTER}
  namespace: ${ES_NS}
spec:
  version: ${ES_VERSION}
  image: ${HARBOR}/${PROJECT}/elasticsearch:${ES_VERSION}
  volumeClaimDeletePolicy: DeleteOnScaledownOnly   # keep the data if this object is deleted by mistake
  http:
    service:
      spec:
        type: LoadBalancer                # users connect to http://<EXTERNAL-IP>:9200
    tls:
      selfSignedCertificate:
        disabled: true                    # plain http, no certificates
  secureSettings:
  - secretName: ad-bind-password          # AD service-account password -> keystore
  nodeSets:
  - name: default
    count: 3                              # no node.roles = every pod has every role
    config:
      ingest.geoip.downloader.enabled: false
      xpack.security.authc.realms.active_directory.ad1:
        order: 2
        domain_name: ${AD_DOMAIN}
        url: "ldap://${AD_DC}:389"
        bind_dn: "${AD_BIND_DN}"
    podTemplate:
      spec:
        imagePullSecrets:
        - name: regcred
        initContainers:
        - name: sysctl                    # sets vm.max_map_count on the node
          securityContext:
            privileged: true
            runAsUser: 0
          command: ['sh', '-c', 'sysctl -w vm.max_map_count=1048576']
        containers:
        - name: elasticsearch
          resources:                      # heap is set automatically to about half the memory
            requests:
              cpu: "2"
              memory: 6Gi
            limits:
              cpu: "2"
              memory: 6Gi
        affinity:
          podAntiAffinity:                # one Elasticsearch pod per worker node
            requiredDuringSchedulingIgnoredDuringExecution:
            - labelSelector:
                matchLabels:
                  elasticsearch.k8s.elastic.co/cluster-name: ${CLUSTER}
              topologyKey: kubernetes.io/hostname
    volumeClaimTemplates:
    - metadata:
        name: elasticsearch-data          # keep this exact name
      spec:
        accessModes: ["ReadWriteOnce"]
        storageClassName: ${STORAGE_CLASS}
        resources:
          requests:
            storage: 50Gi
EOF

kubectl apply -f elasticsearch.yaml
kubectl -n ${ES_NS} get elasticsearch,pods -w      # wait for HEALTH green, NODES 3, PHASE Ready; Ctrl+C
```

**3.3 הכתובת והסיסמה של ה-admin**

```bash
kubectl -n ${ES_NS} get svc ${CLUSTER}-es-http     # EXTERNAL-IP = the address users use
export ES_IP=$(kubectl -n ${ES_NS} get svc ${CLUSTER}-es-http -o jsonpath='{.status.loadBalancer.ingress[0].ip}')
export ELASTIC_PW=$(kubectl -n ${ES_NS} get secret ${CLUSTER}-es-elastic-user -o go-template='{{.data.elastic | base64decode}}')
curl -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cluster/health?pretty"   # "status" : "green"
```

המשתמש המובנה `elastic` הוא ה-admin לשעת חירום: הוא עובד גם כש-AD למטה. שומרים את הסיסמה שלו בכספת.

אם בהתקנה הישנה שלכם לא היה חשבון שירות ל-AD, מוחקים את שורת ה-`bind_dn` ואת בלוק ה-`secureSettings`, ומדלגים על 3.1. אז Elasticsearch מחפש ב-AD בשם המשתמש שמתחבר.

## שלב 4 — פריסת Kibana

‏Kibana מתחבר ל-cluster לבד דרך `elasticsearchRef`. הוא לא צריך הגדרות AD, כי דף ההתחברות שלו מעביר את שם המשתמש והסיסמה ל-Elasticsearch, שבודק אותם מול AD. אותו תוכן נמצא ב-[`manifests/kibana.yaml`](manifests/kibana.yaml).

```bash
cat > kibana.yaml <<EOF
apiVersion: kibana.k8s.elastic.co/v1
kind: Kibana
metadata:
  name: ${CLUSTER}
  namespace: ${ES_NS}
spec:
  version: ${ES_VERSION}
  image: ${HARBOR}/${PROJECT}/kibana:${ES_VERSION}
  count: 1
  elasticsearchRef:
    name: ${CLUSTER}
  http:
    service:
      spec:
        type: LoadBalancer                # users open http://<EXTERNAL-IP>:5601
    tls:
      selfSignedCertificate:
        disabled: true                    # plain http, no certificates
  config:
    telemetry.optIn: false                # no calls to the internet
    telemetry.allowChangingOptInStatus: false
    newsfeed.enabled: false
    xpack.fleet.isAirGapped: true
  podTemplate:
    spec:
      imagePullSecrets:
      - name: regcred
      containers:
      - name: kibana
        resources:
          requests:
            cpu: 500m
            memory: 2Gi
          limits:
            memory: 2Gi
EOF

kubectl apply -f kibana.yaml
kubectl -n ${ES_NS} get kibana -w                  # wait for HEALTH green; Ctrl+C
kubectl -n ${ES_NS} get svc ${CLUSTER}-kb-http     # EXTERNAL-IP = Kibana address
```

פותחים את `http://<Kibana EXTERNAL-IP>:5601` ומתחברים כ-`elastic` עם הסיסמה מ-3.3.

## שלב 5 — מתן גישה לקבוצות AD

‏AD מוכיח מי המשתמש; ‏role mapping מחליט מה מותר לו לעשות. עד שיש mapping, משתמשי AD יכולים להתחבר אבל לא רואים כלום.

**5.1 בודקים משתמש AD וקוראים את הקבוצות שלו**

```bash
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_license" | grep '"type"'   # must say enterprise
curl -s -u 'jdoe' "http://${ES_IP}:9200/_security/_authenticate?pretty"            # asks for jdoe's AD password
```

התשובה צריכה להראות `"authentication_realm" : { "name" : "ad1", ... }`. תחת `metadata.ldap_groups` רואים את ה-DNs המדויקים של הקבוצות להשתמש בהם ב-5.2.

**5.2 יוצרים את ה-role mappings ב-Kibana**

מתחברים ל-Kibana כ-`elastic`, ואז פותחים **Stack Management → Security → Role Mappings → Create role mapping**. יוצרים mapping אחד לכל שורה:

| שם ה-mapping | Roles | כללים (כולם צריכים להתקיים) |
| --- | --- | --- |
| `ad-admins` | `superuser` | ‏`realm.name` = `ad1` וגם `groups` = `CN=Elastic-Admins,OU=Groups,DC=corp,DC=example,DC=com` |
| `ad-viewers` | `viewer` | ‏`realm.name` = `ad1` וגם `groups` = `CN=Elastic-Viewers,OU=Groups,DC=corp,DC=example,DC=com` |

משתמשים ב-DNs האמיתיים של הקבוצות שלכם מ-5.1. roles מובנים אחרים שאפשר לבחור: ‏`editor` (קריאה וכתיבה של מידע ו-dashboards) ו-`kibana_admin`. רק קבוצות אבטחה של AD עובדות; אי אפשר למפות קבוצות תפוצה.

**5.3 מתחברים כמשתמש AD**

מתנתקים מ-Kibana ומתחברים כ-`jdoe` ‏(או `jdoe@corp.example.com`) עם סיסמת ה-AD. מנהל אמור לראות הכול; ‏viewer יכול לפתוח dashboards אבל לא לשנות אותם.

## שלב 6 — בדיקות אחרונות

הפריסה הסתיימה כשכל שמונה התיבות מסומנות.

- [ ] ‏`kubectl -n ${ES_NS} get elasticsearch` מראה `HEALTH green`, ‏`NODES 3`, ‏`PHASE Ready`
- [ ] שלושת ה-pods של Elasticsearch רצים על 3 workers שונים (העמודה `NODE` למטה)
- [ ] 3 ‏PVCs במצב `Bound`, ‏50Gi כל אחד
- [ ] לשני ה-services יש `EXTERNAL-IP`
- [ ] ‏`_cat/nodes` מראה `cdfhilmrstw` (כל ה-roles) בכל 3 ה-nodes ובדיוק `*` אחד (ה-master הנבחר)
- [ ] ‏`_license` מראה `"type" : "enterprise"`
- [ ] ‏Kibana מראה `HEALTH green`
- [ ] מנהל AD ו-viewer של AD יכולים כל אחד להתחבר ל-Kibana עם הגישה הנכונה

```bash
kubectl -n ${ES_NS} get elasticsearch,kibana
kubectl -n ${ES_NS} get pods -o wide
kubectl -n ${ES_NS} get pvc
kubectl -n ${ES_NS} get svc ${CLUSTER}-es-http ${CLUSTER}-kb-http
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_cat/nodes?v&h=name,node.role,master,heap.max"
curl -s -u "elastic:$ELASTIC_PW" "http://${ES_IP}:9200/_license" | grep '"type"'
```

## פתרון תקלות

רוב הבעיות מסגירות את עצמן באחד משלושת המקומות האלה:

```bash
kubectl -n elastic-system logs sts/elastic-operator --tail=100
kubectl -n ${ES_NS} describe pod ${CLUSTER}-es-default-0          # Events at the bottom
kubectl -n ${ES_NS} logs ${CLUSTER}-es-default-0 -c elasticsearch --tail=100
```

| תסמין | סיבה סבירה | תיקון |
| --- | --- | --- |
| `ImagePullBackOff` | שם ה-image שונה מ-Harbor, ‏`regcred` חסר, או שלמשתמש ה-Harbor אין גישה ל-project | משווים את ה-image ב-`describe pod` ל-Harbor; יוצרים מחדש את `regcred` ‏(2.2) |
| ה-pods אף פעם לא מופיעים; ב-events כתוב "violates PodSecurity" | רמת ה-"restricted" של Tanzu חוסמת את ה-pod | מריצים את שתי פקודות ה-`kubectl label ns` ב-2.1 |
| ‏`helm install`: ‏"invalid ownership metadata" | ‏CRDs מההתקנה הישנה | מריצים את הלולאה ב-2.4, ואז מתקינים שוב |
| ה-pod השלישי נשאר `Pending` | ל-worker חסר CPU או זיכרון, או שפחות מ-3 workers זמינים לתזמון | ‏`kubectl describe pod`; מפנים מקום או מוסיפים worker |
| ה-PVC נשאר `Pending` | ‏`STORAGE_CLASS` שגוי | ‏`kubectl get storageclass`; מתקנים את השם ב-`elasticsearch.yaml` ועושים apply |
| ‏`EXTERNAL-IP` נשאר `<pending>` | ל-load balancer של Tanzu אין IP פנוי, או שלא הוגדר אחד ל-cluster הזה | שואלים את מנהל ה-vSphere / NSX; ‏`kubectl describe svc` מראה את הסיבה |
| ה-log: ‏"Realms [active_directory/ad1] were skipped because they are not permitted on the current license" | הרישיון לא הוחל | עושים שוב את 2.3 ובודקים את `_license` |
| התחברות ל-AD נכשלת, וה-log מראה שגיאות חיבור ל-LDAP | ‏DNS או firewall אל ה-domain controller ב-TCP 389 | בודקים מ-pod: ‏`kubectl -n ${ES_NS} exec ${CLUSTER}-es-default-0 -c elasticsearch -- bash -c 'timeout 3 bash -c "</dev/tcp/${AD_DC}/389" && echo open'` |
| התחברות ל-AD נכשלת עם "unable to bind" | ‏`AD_BIND_DN` או הסיסמה של חשבון השירות שגויים | יוצרים מחדש את `ad-bind-password` ‏(3.1), ואז מפעילים מחדש את ה-pods אחד בכל פעם עם `kubectl -n ${ES_NS} delete pod <name>` |
| משתמש AD מתחבר אבל לא רואה כלום | ה-DN של הקבוצה ב-role mapping שונה מהקבוצות של המשתמש | משווים ל-`metadata.ldap_groups` מ-5.1 |

## הסרת הכול

מסירים בסדר הזה: קודם Kibana ו-Elasticsearch, ואז ה-operator. שלבים 2 ו-3 מוחקים מידע ואי אפשר לבטל אותם.

1. ‏`kubectl delete -f kibana.yaml -f elasticsearch.yaml`
2. דיסקי המידע נשארים (בגלל `DeleteOnScaledownOnly`). מוחקים אותם רק כשבטוחים: ‏`kubectl -n ${ES_NS} delete pvc -l elasticsearch.k8s.elastic.co/cluster-name=${CLUSTER}`
3. ‏`helm uninstall elastic-operator -n elastic-system`. ה-CRDs נשארים; התקנה מאוחרת יותר עם אותו שם release לוקחת אותם.
4. אופציונלי: ‏`kubectl delete namespace ${ES_NS} elastic-system` ‏(מוחק גם את `regcred`, את הרישיון ואת ה-secret של AD).

## מקורות

- [הרצת ECK בסביבות air-gapped](https://www.elastic.co/docs/deploy-manage/deploy/cloud-on-k8s/air-gapped-install)
- [הערכים של ה-Helm chart ‏eck-operator, ‏branch 3.3](https://github.com/elastic/cloud-on-k8s/blob/3.3/deploy/eck-operator/values.yaml)
- [ניהול הרישיון ב-ECK](https://www.elastic.co/docs/deploy-manage/license/manage-your-license-in-eck)
- [הגדרות ה-HTTP של ECK ‏(LoadBalancer, ‏TLS)](https://www.elastic.co/docs/deploy-manage/security/k8s-https-settings)
- [ה-virtual memory ב-ECK](https://www.elastic.co/docs/deploy-manage/deploy/cloud-on-k8s/virtual-memory)
- [אימות משתמשים עם Active Directory](https://www.elastic.co/docs/deploy-manage/users-roles/cluster-or-deployment-auth/active-directory)
- [vSphere with Tanzu: ‏Pod Security Admission ל-TKr 1.25 ומעלה](https://docs.vmware.com/en/VMware-vSphere/8.0/vsphere-with-tanzu-tkg/GUID-B57DA879-89FD-4C34-8ADB-B21CB3AE67F6.html)
