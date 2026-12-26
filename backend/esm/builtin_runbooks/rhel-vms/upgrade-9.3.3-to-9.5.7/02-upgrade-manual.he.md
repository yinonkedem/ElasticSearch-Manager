---
topic: שדרוג
---

# Runbook: שדרוג Elasticsearch, ‏Kibana ו-Logstash מ-9.3.3 ל-9.5.7 בשרתי RHEL 9, ידנית (air-gapped)

נכתב ב-2026-12-14. כל פעולה לפי הסדר, עם כל פקודה, ובלי סקריפטים. אותו שדרוג עם סקריפטים שעושים ובודקים כל שלב: ‏[01-upgrade-with-scripts.md](01-upgrade-with-scripts.md). מבוסס על [מדריך ה-rolling upgrade](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/elasticsearch) של Elastic.

## הסדר (קוראים פעם אחת)

| # | שלב | איפה | מה המשתמשים מרגישים |
| --- | --- | --- | --- |
| 0 | חבילות לתוך ה-air gap, ‏checksums | ‏Windows, ואז כל שרת | כלום |
| 1 | בדיקות לפני השדרוג | כל node | כלום |
| 2 | Snapshot | כל node | כלום |
| 3 | הפעלת machine learning upgrade mode (רק עם anomaly jobs או datafeeds) | כל node | ה-ML jobs מושהים |
| 4 | **Elasticsearch, ‏node אחד בכל פעם**, לפי הסדר של Elastic | כל node | כלום (ה-cluster צהוב בין nodes) |
| 5 | סגירת השדרוג של Elasticsearch | כל node | ה-ML jobs רצים שוב |
| 6 | סיסמה להצפנת ה-cluster state | כל node, ואז פעם אחת | כלום |
| 7 | **Kibana**: עוצרים את כל ה-Kibana, ואז משדרגים אותם | כל שרת Kibana | **Kibana למטה** |
| 8 | **Logstash**, שרת אחד בכל פעם | כל שרת Logstash | כמה דקות לכל שרת; ‏Beats מחכים ומנסים שוב |
| 9 | בדיקות אחרונות | בכל מקום | — |

**סדר ה-nodes** (של Elastic): קודם data nodes, לפי tier: ‏frozen, ‏cold, ‏warm, ‏hot, ואז שאר ה-data nodes. אחר כך nodes שהם לא data ולא master-eligible ‏(ml, ‏ingest, ‏coordinating, ‏transform). אחר כך nodes שהם master-eligible. ‏Node עם כמה roles הולך ב-**קבוצה הראשונה** שמתאימה לו. בתוך קבוצה הסדר חופשי, חוץ מ-**ה-master הנבחר, שהולך אחרון**. כשלכל node יש את כל ה-roles (כמו עם `elk-airgap`), כל ה-nodes בקבוצה הראשונה: משדרגים את האחרים בכל סדר, וה-master הנבחר אחרון.

**אין דרך למטה.** מרגע ש-node רץ על 9.5.7 הוא לא יכול לחזור ל-9.3.3: ה-snapshot של שלב 2 הוא הדרך חזרה. אף פעם לא מריצים יותר מ-2 גרסאות ב-cluster, ואף פעם לא מפעילים node לפני שהקודם הסתיים (שלב 4.10).

**מוסכמות.** מקלידים כל פקודה כ-`root` ‏(`sudo -i`). הדוגמאות משתמשות בשרתים האלה; שמים את שלכם:

| שרת | מריץ | IP |
| --- | --- | --- |
| es-node1, es-node2, es-node3 | ‏Elasticsearch (כל ה-roles) | 10.0.0.11, 10.0.0.12, 10.0.0.13 |
| kibana1 | Kibana | 10.0.0.21 |
| logstash1 | Logstash | 10.0.0.31 |

מה ש-9.4 ו-9.5 משנות, ומה עושים לגבי זה, נמצא בטבלה "מה משתנה בין 9.3.3 ל-9.5.7" ב-[01-upgrade-with-scripts.md](01-upgrade-with-scripts.md#מה-משתנה-בין-933-ל-957). שלב 1.8 בודק כל פריט.

## הפקודה `es` לכל לשונית SSH

מדביקים את הבלוק הזה בכל לשונית שבה קוראים ל-Elasticsearch, אחרי `sudo -i`. הוא מבקש את הסיסמה של `elastic` פעם אחת (היא לא מוצגת) ויוצר פקודה קצרה, `es`, שקוראת ל-cluster. הסיסמה אף פעם לא מופיעה בשורת פקודה, ולכן אף פעם לא מופיעה ב-`ps`.

```bash
# a node that stays UP while you work: never the node you upgrade
export ES_URL=https://10.0.0.11:9200
# the CA of port 9200 (on Kibana: the one in kibana.yml)
export ES_CA=/etc/elasticsearch/certs/http_ca.crt
export TARGET_VERSION=9.5.7
# paste the elastic password, Enter (it does not show)
read -rs ELASTIC_PASSWORD; export ELASTIC_PASSWORD
es() { curl -sS --cacert "$ES_CA" -K <(printf 'user = "elastic:%s"\n' "$ELASTIC_PASSWORD") \
  -H 'Content-Type: application/json' -X "$1" "$ES_URL$2" "${@:3}"; echo; }
es GET /                                              # test: shows the cluster name and version
```

משתמשים בה כ-`es METHOD PATH [-d 'JSON']`, למשל `es GET '/_cat/nodes?v'`. שמים נתיב עם `?` או `&` בגרשיים בודדים. כדי לקרוא ל-node מסוים: ‏`ES_URL=https://10.0.0.12:9200 es GET /`.

## שלב 0 — חבילות

### 0.1 בצד של האינטרנט (Windows PowerShell)

```powershell
$v   = "9.5.7"
$dir = "C:\elastic-transfer\elk-rpm-$v"
New-Item -ItemType Directory -Force $dir | Out-Null
Set-Location $dir
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$ProgressPreference = 'SilentlyContinue'
$base = "https://artifacts.elastic.co/downloads"
foreach ($p in "elasticsearch", "kibana", "logstash") {
  Invoke-WebRequest "$base/$p/$p-$v-x86_64.rpm"        -OutFile "$p-$v-x86_64.rpm"
  Invoke-WebRequest "$base/$p/$p-$v-x86_64.rpm.sha512" -OutFile "$p-$v-x86_64.rpm.sha512"
}
Get-ChildItem *.rpm | ForEach-Object {
  $want = (Get-Content "$($_.Name).sha512" -Raw).Split(' ')[0].Trim().ToLower()
  $got  = (Get-FileHash -Algorithm SHA512 $_.FullName).Hash.ToLower()
  "{0}: {1}" -f $_.Name, $(if ($got -eq $want) { "OK" } else { "MISMATCH - download again" })
}
```

‏3 שורות שמסתיימות ב-`OK`. ‏Plugins, רק אם שלב 1.5 מוצא כאלה: ה-build של 9.5.7 של plugin של Elasticsearch נמצא ב-`https://artifacts.elastic.co/downloads/elasticsearch-plugins/<name>/<name>-9.5.7.zip`; ‏plugin של Logstash ש-9.5.7 לא כולל צריך חבילה אופליין ([01-upgrade-with-scripts.md, נספח C](01-upgrade-with-scripts.md#נספח-c-חבילת-plugins-אופליין-ל-logstash)).

### 0.2 כל שרת — העלאה ובדיקה

ב-MobaXterm, גוררים את החבילה של כל שרת ואת ה-`.sha512` שלה לתיקיית הבית שלו: ‏`elasticsearch-9.5.7-x86_64.rpm` לכל node של Elasticsearch, ‏`kibana-9.5.7-x86_64.rpm` לכל שרת Kibana, ‏`logstash-9.5.7-x86_64.rpm` לכל שרת Logstash. אחר כך בכל אחד:

```bash
cd ~ && sha512sum -c *-9.5.7-x86_64.rpm.sha512          # must print: ... OK
df -h /usr/share /var/log                  # about 2 GB free in /usr/share
```

## שלב 1 — בדיקות לפני השדרוג

ב-es-node1, עם הפקודה `es`. כל בדיקה אומרת מה תקין.

**1.1 תקינות וגרסאות**

```bash
es GET '/_cluster/health?filter_path=status,number_of_nodes,unassigned_shards,initializing_shards,relocating_shards'
es GET '/_cat/nodes?v&h=name,ip,version,node.role,master,disk.used_percent,heap.percent&s=name'
```

תקין: ‏`"status":"green"`, כל node על `9.3.3`, מספר ה-nodes הנכון.

**1.2 רושמים את הסדר שלכם.** מהעמודה `node.role` ‏(`c` ‏cold, ‏`d` ‏data, ‏`f` ‏frozen, ‏`h` ‏hot, ‏`s` ‏content, ‏`w` ‏warm, ‏`m` ‏master-eligible, ‏`v` ‏voting-only, ‏`l` ‏ml, ‏`i` ‏ingest, ‏`t` ‏transform, ‏`r` ‏remote client) ומה-`*` בעמודה `master` (ה-master הנבחר), ממלאים את הסדר לפי הכללים של "הסדר" שלמעלה. הקריאה של Elastic שמציגה את ה-nodes של role אחד, למשל ה-frozen data nodes:

```bash
es GET '/_nodes/data_frozen:true/_none?filter_path=nodes.*.name'
```

| סדר | Node | Roles | הסתיים |
| --- | --- | --- | --- |
| 1 | es-node2 | cdfhilmrstw | ☐ |
| 2 | es-node3 | cdfhilmrstw | ☐ |
| 3 (ה-master הנבחר, אחרון) | es-node1 | cdfhilmrstw | ☐ |

**1.3 הקצאת ה-shards פועלת, אין transient או archived settings**

```bash
es GET '/_cluster/settings?flat_settings=true'
es GET '/*/_settings?flat_settings=true&filter_path=**.settings.archived*'
```

תקין: אין `cluster.routing.allocation.enable` ‏(או `"all"`), ‏`"transient":{}` ריק, ו-`{}` בקריאה השנייה. ‏Archived settings מוסרים בשלב 5.4.

**1.4 דיסק:** כל node מתחת ל-85% (ה-low watermark; מעליו, replicas לא חוזרים ל-node הזה):

```bash
es GET '/_cat/allocation?v&h=node,disk.percent,disk.avail,shards'
```

**1.5 ‏Plugins**, בכל שרת:

```bash
/usr/share/elasticsearch/bin/elasticsearch-plugin list      # Elasticsearch nodes; empty = none
ls /usr/share/kibana/plugins                                # Kibana; empty = none
```

כל plugin צריך את ה-build שלו ל-9.5.7 ‏(0.1).

**1.6 הגדרות שהשדרוג נוגע בהן**, בכל node של Elasticsearch:

```bash
rpm -V elasticsearch | grep -E 'jvm.options|log4j2'               # empty = you did not edit them
grep -nE '^\s*(cluster.initial_master_nodes|discovery.seed)' /etc/elasticsearch/elasticsearch.yml
grep -nE 'RESTART_ON_UPGRADE|ES_JAVA_HOME' /etc/sysconfig/elasticsearch
```

תקין: אין שורת `jvm.options` (שינויים שייכים ל-`/etc/elasticsearch/jvm.options.d/`; ‏RPM משאיר `jvm.options` ערוך וכותב `jvm.options.rpmnew`); ‏`discovery.seed_hosts` מוגדר ו-`cluster.initial_master_nodes` לא (שמים אותו בהערה אם הוא מוגדר); ‏`RESTART_ON_UPGRADE` ו-`ES_JAVA_HOME` בהערה.

**1.7 ‏Machine learning**

```bash
es GET '/_ml/anomaly_detectors?allow_no_match=true&filter_path=count'
es GET '/_ml/datafeeds?allow_no_match=true&filter_path=count'
es GET '/_ml/trained_models/_stats?filter_path=trained_model_stats.model_id,trained_model_stats.deployment_stats.state'
```

אם אחד משני המונים הראשונים גדול מ-0, עושים את שלב 3. ‏Model deployments ‏(E5, למשל) עוברים לבד כש-node מופעל מחדש.

**1.8 מה ש-9.4 ו-9.5 משנות, ב-cluster שלכם**

```bash
# {} = no downsample action: nothing to do
es GET '/_ilm/policy?filter_path=*.policy.phases.*.actions.downsample'
# "time_series" = read the TSDB line of the table
es GET '/_data_stream?filter_path=data_streams.name,data_streams.index_mode'
# {} = no remote clusters
es GET '/_remote/info'
# items for version 10, not for this upgrade
es GET '/_migration/deprecations?pretty'
```

בשרתי ה-Kibana ובשרתי ה-Logstash:

```bash
# Kibana
grep -nE 'proxyUrl|i18n' /etc/kibana/kibana.yml
# Logstash (the second one: empty = the bundled Java)
grep -rnE 'partitioner|\bpipe\s*\{|elastic_integration' /etc/logstash/conf.d/
grep -nE 'JAVA_HOME' /etc/sysconfig/logstash /etc/logstash/startup.options
```

תקין: אין `partitioner => "default"` או `"uniform_sticky"`, אין output של `pipe {` ‏(או שיש חבילה אופליין), ואין Java משלכם שישן מ-21.

**1.9 המקום ל-migration של Kibana:** הדיסק הפנוי של כל node גדול יותר מפי שניים מהגודל של ה-indices האלה:

```bash
es GET '/_cat/indices/.kibana*?v&h=index,store.size&expand_wildcards=all'
```

## שלב 2 — ‏Snapshot

**2.1 ה-repository.** בודקים שהוא קיים ושכל node יכול לכתוב אליו:

```bash
es GET '/_snapshot/_all?filter_path=*.type,*.settings.location'
es POST /_snapshot/backup/_verify
```

עדיין אין repository? צריך תיקייה משותפת אחת (NFS) שמחוברת באותו נתיב בכל node, בבעלות `elasticsearch`, שרשומה ב-`path.repo` בכל `elasticsearch.yml` ‏(`path.repo: ["/mnt/es-backup"]`), והפעלה מחדש של כל node, אחד בכל פעם, עם המתנה לירוק ביניהם. עושים את זה כמה ימים לפני. אחר כך רושמים אותו פעם אחת:

```bash
es PUT /_snapshot/backup -d '{"type":"fs","settings":{"location":"/mnt/es-backup"}}'
```

**2.2 מצלמים את ה-snapshot** ממש לפני שלב 3, עם כל ה-indices, ה-cluster state וכל ה-feature states ‏(ה-saved objects של Kibana, משתמשים, roles):

```bash
SNAP=pre-upgrade-9.5.7-$(date +%Y%m%d-%H%M); echo $SNAP          # write the name down
es PUT "/_snapshot/backup/$SNAP" -d '{"include_global_state":true}'
es GET "/_snapshot/backup/$SNAP?filter_path=snapshots.state,snapshots.shards,snapshots.feature_states.feature_name"
```

חוזרים על הפקודה האחרונה עד `"state":"SUCCESS"` ‏(`IN_PROGRESS` = עדיין רץ). ‏`PARTIAL` או `FAILED`: מתקנים את הסיבה ומצלמים שוב; לא מתחילים בלעדיו.

## שלב 3 — ‏Machine learning upgrade mode (רק אם 1.7 מצא jobs או datafeeds)

```bash
es POST '/_ml/set_upgrade_mode?enabled=true&timeout=10m'      # good: {"acknowledged":true}
```

זה משהה את ה-anomaly jobs וה-datafeeds עד שלב 5.3.

## שלב 4 — ‏Elasticsearch, ‏node אחד בכל פעם

עושים את 4.1 עד 4.10 על ה-node **הראשון** בסדר שלכם (1.2), ואז את כולם שוב על ה-node הבא, עד האחרון (ה-master הנבחר).

עובדים בלשונית של ה-node שמשדרגים. ה-`ES_URL` שלו צריך להצביע על node **אחר**, שנשאר למעלה: למשל ב-es-node1 ‏`export ES_URL=https://10.0.0.12:9200`.

**4.1 מוכנים?**

```bash
es GET '/_cluster/health?filter_path=status,initializing_shards,relocating_shards'
es GET '/_cat/nodes?v&h=name,version,master&s=name'
```

ממשיכים רק עם `green`, או, אחרי ה-node הראשון, ‏`yellow` עם `"initializing_shards":0,"relocating_shards":0`. אף פעם לא יותר מ-2 גרסאות ברשימה.

**4.2 משהים את הקצאת ה-replicas** ‏(data nodes; ‏node ייעודי של master או ml מדלג על 4.2 ו-4.9):

```bash
es PUT /_cluster/settings -d '{"persistent":{"cluster.routing.allocation.enable":"primaries"}}'
```

**4.3 ‏Flush** (התאוששות מהירה יותר אחר כך; ‏`"failed":0` תקין, וכישלון כאן לא קריטי):

```bash
es POST '/_flush?filter_path=_shards'
```

**4.4 עוצרים את ה-node**

```bash
systemctl stop elasticsearch
systemctl is-active elasticsearch                           # inactive
```

**4.5 מתקינים את החבילה החדשה.** ה-`elasticsearch.yml`, ה-`jvm.options.d`, ה-keystore וה-certificates שלכם נשארים כמו שהם.

```bash
rpm -Uvh ~/elasticsearch-9.5.7-x86_64.rpm
rpm -q elasticsearch                                        # elasticsearch-9.5.7-1.x86_64
systemctl daemon-reload
# new default files next to the ones you edited: compare them later
find /etc/elasticsearch -name '*.rpmnew'
```

אזהרת חתימה (`NOKEY`, או שהמפתח נדחה) תקינה ב-RHEL 9: בדיקת ה-SHA-512 של 0.2 מגינה על החבילה.

**4.6 ‏Plugins** (רק אם 1.5 הציג כאלה), לכל plugin:

```bash
P=analysis-icu                                     # the plugin's name, from 1.5
/usr/share/elasticsearch/bin/elasticsearch-plugin remove "$P"
/usr/share/elasticsearch/bin/elasticsearch-plugin install --batch "file:///root/$P-9.5.7.zip"
```

**4.7 מפעילים את ה-node.** ‏`systemctl` מחכה עד שה-node מוכן (עד 15 דקות):

```bash
systemctl start elasticsearch
systemctl is-active elasticsearch                           # active
```

אם זה נכשל: ‏`journalctl -u elasticsearch -n 50` ו-`tail -n 100 /var/log/elasticsearch/<cluster name>.log`. ה-`ERROR` הראשון מציין את ההגדרה. מתקנים, ומפעילים שוב.

**4.8 ה-node חזר** עם 9.5.7 (חוזרים על זה עד שהוא ברשימה):

```bash
es GET '/_cat/nodes?v&h=name,version,master&s=name'
```

**4.9 מחזירים את ההקצאה**

```bash
es PUT /_cluster/settings -d '{"persistent":{"cluster.routing.allocation.enable":null}}'
```

**4.10 מחכים ל-shards.** הלולאה הזו מראה את התקינות כל 10 שניות; עוצרים אותה עם **Ctrl+C**:

```bash
while :; do
  es GET '/_cluster/health?filter_path=status,initializing_shards,relocating_shards,unassigned_shards'
  sleep 10
done
```

ה-node הסתיים כשהמצב **ירוק**, או **צהוב כש-`initializing_shards` ו-`relocating_shards` שניהם 0**. צהוב תקין עד ה-node האחרון: אי אפשר להקצות replica ל-node שרץ על גרסה ישנה יותר מה-primary שלו. מה מועתק:

```bash
es GET '/_cat/recovery?v&active_only=true&h=index,shard,stage,source_node,target_node,bytes_percent'
```

מסמנים את ה-node בטבלה שלכם, ואז 4.1 על הבא.

## שלב 5 — סגירת השדרוג של Elasticsearch

אחרי ה-node האחרון, על כל node:

**5.1 כל node על 9.5.7**

```bash
es GET '/_cat/nodes?v&h=name,version,master&s=name'
```

**5.2 ההקצאה פועלת, וירוק** (הלולאה של 4.10 עד `green`):

```bash
es GET '/_cluster/settings?flat_settings=true&filter_path=**.allocation.enable'      # {} = on
es GET '/_cluster/health?filter_path=status'
```

אם התשובה הראשונה עדיין מראה `primaries`, מריצים את הפקודה של 4.9. לא ירוק אחרי זמן מה: ‏`es GET /_cluster/allocation/explain?pretty` אומר למה.

**5.3 מכבים את machine learning upgrade mode** (רק אם עשיתם את שלב 3):

```bash
es POST '/_ml/set_upgrade_mode?enabled=false&timeout=10m'
es GET '/_ml/info?filter_path=upgrade_mode'                                            # false
```

**5.4 ‏Archived settings** (הגדרות ש-9.5 כבר לא מכירה; רק אם 1.3 או הקריאה הזו מוצאות כאלה):

```bash
es GET '/_cluster/settings?flat_settings=true&filter_path=**.archived*'
es PUT /_cluster/settings -d '{"persistent":{"archived.*":null}}'
# for each index that 1.3 listed (put its name in I)
I=my-old-index
es PUT "/$I/_settings" -d '{"archived.*":null}'
```

**5.5 ה-health report**

```bash
es GET '/_health_report?verbose=false&filter_path=status,indicators.*.status,indicators.*.symptom'
```

## שלב 6 — סיסמה להצפנת ה-cluster state

ל-cluster שנוצר לפני 9.5 אין סיסמה להצפנת ה-cluster state אחרי השדרוג. הוא נשאר תקין, אבל יכולות ששומרות סודות ב-cluster state לא יכולות לשמור אותם (HTTP 503) עד שלכל node יש סיסמה. הסדר של Elastic: **קודם שתי ההגדרות בכל node, ואז reload אחד לכל ה-nodes בבת אחת.** בלי הפעלה מחדש. עושים את זה רק עכשיו: ‏node של 9.3.3 לא עולה עם הגדרת keystore שהוא לא מכיר.

**6.1 כל node של Elasticsearch.** זה שם סיסמה אקראית ואת ה-id שלה `v1` ב-keystore של ה-node. הסיסמה היא לכל node בנפרד ונשארת רק שם: אין צורך לרשום אותה.

```bash
KS=/usr/share/elasticsearch/bin/elasticsearch-keystore
openssl rand -base64 32 | tr -d '\n' | $KS add -x cluster.state.encryption.password.v1
printf v1 | $KS add -x -f cluster.state.encryption.active_password_id
chown root:elasticsearch /etc/elasticsearch/elasticsearch.keystore
chmod 660 /etc/elasticsearch/elasticsearch.keystore
$KS list | grep cluster.state                      # the two settings
```

(אם ל-keystore יש סיסמה, ‏`$KS add cluster.state.encryption.password.v1` מבקש אותה, ואז את הערך: מקלידים סיסמה אקראית ארוכה. אחר כך `$KS add -f cluster.state.encryption.active_password_id` ומקלידים `v1`.)

**6.2 פעם אחת, על כל node**, אחרי 6.1 על **כל** node:

```bash
es POST '/_nodes/reload_secure_settings?filter_path=nodes.*.name,nodes.*.reload_exception'
```

תקין: השם של כל node ובלי `reload_exception`. ‏(keystore עם סיסמה: מוסיפים `-d '{"secure_settings_password":"<keystore password>"}'`.)

**6.3 בודקים כל node** (שולחים לכל אחד):

```bash
for n in 10.0.0.11 10.0.0.12 10.0.0.13; do
  echo "== $n"
  ES_URL=https://$n:9200 es GET '/_health_report/cluster_state_encryption?pretty' | grep -E '"status"|password_id'
done
```

תקין: ‏`"status" : "green"` עם `"active_password_id" : "v1"` ו-`"metadata_password_id" : "v1"` בכל node.

**Node שמתווסף ל-cluster הזה בהמשך** מקבל את 6.1 לפני העלייה הראשונה שלו.

## שלב 7 — ‏Kibana

ל-Kibana **אין rolling upgrade**: ‏Kibana ישן ו-Kibana חדש שרצים יחד עלולים לאבד saved objects. כל ה-Kibana נעצרים קודם. ‏Kibana למטה עד 7.5.

**7.1 כל שרת Kibana — עצירה**

```bash
systemctl stop kibana
systemctl is-active kibana                                   # inactive
ss -Hltn 'sport = :5601'                                     # empty: nothing listens any more
```

**7.2 ‏kibana1 — התקנה.** ה-`kibana.yml`, ה-keystore של Kibana וה-certificates שלכם נשארים.

```bash
rpm -Uvh ~/kibana-9.5.7-x86_64.rpm
rpm -q kibana                                                # kibana-9.5.7-1.x86_64
systemctl daemon-reload
find /etc/kibana -name '*.rpmnew'
```

‏Plugins (רק אם 1.5 הציג כאלה): ‏`/usr/share/kibana/bin/kibana-plugin remove <name>`, ואז `/usr/share/kibana/bin/kibana-plugin install file:///root/<plugin>-9.5.7.zip`.

**7.3 משאירים את Kibana באנגלית** (9.5 הולך לפי שפת הדפדפן). מדלגים על זה אם רוצים את זה.

```bash
cp -p /etc/kibana/kibana.yml /etc/kibana/kibana.yml.bak-$(date +%Y%m%d)
printf 'i18n.detectBrowserLocale: false\ni18n.allowLocaleCookie: false\n' >> /etc/kibana/kibana.yml
```

**7.4 מפעילים, ומחכים שיהיה available.** העלייה הראשונה עושה migration ל-saved objects: כמה דקות.

```bash
systemctl start kibana
tail -f /var/log/kibana/kibana.log            # wait for "Kibana is now available", then Ctrl+C
```

בודקים את הגרסה ואת המצב (זה מבקש את הסיסמה של `elastic`; משתמשים ב-`https` אם `server.ssl.enabled: true`, ובכתובת של `server.host` אם היא לא `0.0.0.0`):

```bash
curl -s -u elastic http://127.0.0.1:5601/api/status |
  python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["version"]["number"], d["status"]["overall"]["level"])'
```

תקין: ‏`9.5.7 available`.

**7.5 שאר שרתי ה-Kibana:** ‏7.2 עד 7.4 בכל אחד (אפשר יחד, עכשיו שהראשון עשה migration). אחר כך בדפדפן: מתחברים, וטוענים מחדש עם **Ctrl+F5** אם דף נראה לא תקין.

## שלב 8 — ‏Logstash

בכל שרת Logstash, **אחד בכל פעם**.

**8.1 עצירה.** ‏Logstash מסיים קודם את האירועים שבדרך; עם persistent queue האירועים שמחכים נשארים על הדיסק. שולחי Beats מחכים ומנסים שוב.

```bash
systemctl stop logstash
systemctl is-active logstash                                 # inactive
```

**8.2 התקנה.** ‏`logstash.yml`, ‏`pipelines.yml`, ‏`conf.d`, ‏`jvm.options` וה-keystore של Logstash נשארים.

```bash
rpm -Uvh ~/logstash-9.5.7-x86_64.rpm
rpm -q logstash                                              # logstash-9.5.7-1.x86_64
systemctl daemon-reload
find /etc/logstash -name '*.rpmnew'
```

חבילת plugins אופליין (רק אם צריך): ‏`/usr/share/logstash/bin/logstash-plugin install file:///root/logstash-offline-plugins-9.5.7.zip`.

**8.3 בודקים את ההגדרות** כמשתמש `logstash`, בערך דקה. לכל `path.config` ב-`/etc/logstash/pipelines.yml` (כאן ברירת המחדל, `conf.d`):

```bash
install -d -o logstash -g logstash /var/lib/logstash/configtest
# the keystore password, if any, comes from /etc/sysconfig/logstash
( set -a; [ -r /etc/sysconfig/logstash ] && . /etc/sysconfig/logstash; set +a
  runuser -u logstash -- /usr/share/logstash/bin/logstash --path.settings /etc/logstash \
    --path.data /var/lib/logstash/configtest \
    --path.config '/etc/logstash/conf.d/*.conf' --config.test_and_exit )
rm -rf /var/lib/logstash/configtest
```

תקין: ‏`Configuration OK`. אחרת השגיאה מציינת את הקובץ ואת השורה: מתקנים לפני 8.4.

**8.4 הפעלה ובדיקה**

```bash
systemctl start logstash
# 9.5.7 and green (after a minute)
curl -s 'http://127.0.0.1:9600/?pretty' | grep -E '"version"|"status"'
curl -s 'http://127.0.0.1:9600/_node/stats/pipelines?filter_path=pipelines.*.events&pretty'
```

מריצים את הפקודה האחרונה פעמיים בהפרש של דקה: המספרים של `in` ו-`out` גדלים כשאירועים נכנסים. ‏(`api.http.host` ב-`logstash.yml` קובע את הכתובת של פורט 9600.)

## שלב 9 — בדיקות אחרונות

על כל node:

```bash
es GET '/_cat/nodes?v&h=name,version,master&s=name'          # every node 9.5.7
es GET '/_cluster/health?filter_path=status'                 # green
es GET '/_ml/info?filter_path=upgrade_mode'                  # false
es GET '/_ml/trained_models/_stats?filter_path=trained_model_stats.model_id,trained_model_stats.deployment_stats.state'
es GET '/_health_report?verbose=false&filter_path=status,indicators.*.status'
# twice, a minute apart: the counts grow
es GET '/_cat/indices/logs-*?v&h=index,docs.count&s=index'
```

בכל שרת: ‏`systemctl is-active elasticsearch` ‏(או `kibana`, ‏`logstash`) אומר `active`, ו-`systemctl is-enabled ...` אומר `enabled`.

אם אתם משתמשים בחיפוש סמנטי עם E5: ‏`es POST /_inference/text_embedding/e5 -d '{"input":"test"}'` עונה עם וקטור.

אחר כך: קבצי ה-`.rpmnew` מ-4.5, ‏7.2 ו-8.2, משווים אותם לשלכם כשיש זמן; שולחי Beats ו-Elastic Agent אחר כך, בקצב שלכם (שולחים של 9.3 עובדים עם cluster של 9.5.7). שומרים את ה-RPMs של 9.3.3 ואת ה-snapshot עד שאתם בטוחים.

## כשמשהו משתבש

| מה רואים | למה | מה עושים |
| --- | --- | --- |
| `curl: (60) SSL certificate problem` | ‏`ES_CA` הוא לא ה-CA של פורט 9200, או ש-`ES_URL` משתמש בשם שאין ב-certificate | משתמשים בקובץ ה-CA ובכתובת (IP) שה-certificate מציין |
| `"status":401` | סיסמה שגויה ב-`ELASTIC_PASSWORD` | ‏`read -rs ELASTIC_PASSWORD; export ELASTIC_PASSWORD` שוב |
| ‏`es` נתקע או `Connection refused` | ‏`ES_URL` מצביע על ה-node שעצרתם | ‏`export ES_URL=` ל-node אחר |
| ה-node לא עולה אחרי `rpm -U` | בדרך כלל הגדרה | ה-`ERROR` הראשון ב-log מציין אותה; משווים לקובץ ה-`.rpmnew`; ‏`systemctl start elasticsearch` שוב |
| ה-node עולה אבל לא מופיע ב-`_cat/nodes` | הוא לא מגיע לאחרים ב-9300, או ש-`cluster.initial_master_nodes` מוגדר | ה-log; שמים בהערה את `cluster.initial_master_nodes`; בודקים את ה-firewall |
| צהוב הרבה זמן אחרי 4.9 | ‏shards גדולים מועתקים | קריאת ה-recovery של 4.10; מחכים |
| צהוב עם 0 initializing אחרי ה-node האחרון | אי אפשר להקצות replica | ‏`es GET '/_cluster/allocation/explain?pretty'` ‏(לעיתים קרובות דיסק מעל 85%) |
| ‏Kibana: ‏`Kibana server is not ready yet` הרבה זמן | ה-migration עדיין רץ, או שנכשל | ‏`tail -f /var/log/kibana/kibana.log`. אף פעם לא מפעילים עכשיו Kibana ישן |
| ‏Kibana: ‏`This version of Kibana requires Elasticsearch v9.5.7 on all nodes` | ‏node עדיין רץ על 9.3.3 | מסיימים את שלב 4 |
| ‏Logstash: שגיאת `partitioner` של kafka | הוסר ב-9.5 | מסירים את שורת ה-`partitioner` |
| ‏Logstash: ‏`Couldn't find any output plugin named 'pipe'` | ה-plugin יצא מהחבילה ב-9.5 | חבילה אופליין, 8.2 |
| ‏HTTP 503 כששומרים סוד של connector או data source | אין סיסמה להצפנת ה-cluster state | שלב 6 |

**הדרך חזרה.** אי אפשר להוריד גרסה של Elasticsearch. לפני ה-node הראשון, עצירה לא עולה כלום. אחריו, התשובה הרגילה היא לתקן את הסיבה ולסיים. דרך חזרה אמיתית פירושה cluster ‏9.3.3 חדש עם תיקיות מידע ריקות ושחזור של ה-snapshot משלב 2 (`es POST /_snapshot/backup/<name>/_restore -d '{"include_global_state":true}'`); מה שנכתב אחרי ה-snapshot אובד. רק ה-saved objects של Kibana: משחזרים רק את ה-feature state ‏`kibana`, כשכל ה-Kibana עצורים.

## מקורות

- [Elastic: שדרוג Elasticsearch ‏(rolling upgrade)](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/elasticsearch)
- [Elastic: הכנה לשדרוג](https://www.elastic.co/docs/deploy-manage/upgrade/prepare-to-upgrade) ו-[מסלולי שדרוג](https://www.elastic.co/docs/deploy-manage/upgrade)
- [Elastic: שדרוג Kibana](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/kibana)
- [Elastic: שדרוג Logstash עם package managers](https://www.elastic.co/docs/reference/logstash/upgrading-using-package-managers)
- [Elastic: הצפנת ה-cluster state ‏(9.5+)](https://www.elastic.co/docs/reference/elasticsearch/cluster-state-encryption-key)
- [Elastic: ה-breaking changes של Elasticsearch](https://www.elastic.co/docs/release-notes/elasticsearch/breaking-changes) וה-[known issues](https://www.elastic.co/docs/release-notes/elasticsearch/known-issues)
- [Elastic: ה-breaking changes של Kibana](https://www.elastic.co/docs/release-notes/kibana/breaking-changes) וה-[breaking changes של Logstash](https://www.elastic.co/docs/release-notes/logstash/breaking-changes)
