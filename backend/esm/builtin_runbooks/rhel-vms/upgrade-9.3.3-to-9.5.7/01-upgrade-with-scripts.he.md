---
topic: שדרוג
---

# Runbook: שדרוג Elasticsearch, ‏Kibana ו-Logstash מ-9.3.3 ל-9.5.7 בשרתי RHEL 9, עם סקריפטים (air-gapped)

נכתב ב-2026-12-14. ל-cluster שהותקן מ-RPMs: ‏data nodes של Elasticsearch, שרת Kibana אחד או יותר ו-Logstash, על RHEL 9 בלי גישה לאינטרנט. מבוסס על [מדריך ה-rolling upgrade](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/elasticsearch) של Elastic. אותם שלבים ידנית, עם כל פקודה: ‏[02-upgrade-manual.md](02-upgrade-manual.md).

## איך זה עובד (קוראים פעם אחת)

- **הסדר קבוע.** גיבוי (snapshot) ← Elasticsearch, **node אחד בכל פעם** ← סגירת השדרוג של Elasticsearch ← Kibana (**כל ה-Kibana נעצרים קודם**) ← Logstash ← בדיקות אחרונות. הכלל של Elastic ל-nodes: קודם data nodes ‏(frozen, ‏cold, ‏warm, ‏hot, ואז שאר ה-data nodes), אחר כך nodes שהם לא data ולא master-eligible, אחר כך nodes שהם master-eligible, ו-**ה-master הנבחר אחרון**. כשלכל node יש את כל ה-roles, כולם data nodes ורק ה-master הנבחר צריך לחכות לסוף. ‏`plan.sh` מחשב את הסדר של ה-cluster שלכם ומראה אותו.
- **אין דרך למטה.** מרגע ש-node רץ על 9.5.7, ‏Elasticsearch לא יכול לחזור ל-9.3.3. ה-snapshot של חלק 4 הוא הדרך היחידה חזרה. לא מתחילים את השדרוג בלעדיו.
- **אותה תיקייה בכל שרת**, ב-`/opt/elk-upgrade`. קובץ אחד בה, `scripts/env.sh`, מפרט את השרתים שלכם. כל סקריפט קורא אותו ומבין לבד מה מותקן בשרת שהוא רץ עליו.
- **כל שלב אומר איפה מקלידים אותו:** שם של שרת, או **ALL** (כל השרתים; ה-**MultiExec** של MobaXterm שולח את מה שמקלידים לכל הלשוניות הפתוחות), או **ALL ES** (כל ה-nodes של Elasticsearch).
- **כל סקריפט מסתיים ב-**`Result: 12 passed, 1 warnings, 0 failed`. **ממשיכים רק כשכתוב `0 failed`.** שורת `[FAIL]` אומרת מה לא בסדר: מתקנים ומריצים שוב את אותה פקודה. הרצה של סקריפט פעמיים תמיד בטוחה: סקריפט שדרוג שנעצר באמצע מסיים את העבודה כשמריצים אותו שוב.
- **סיסמאות** מתבקשות ואף פעם לא נשמרות. כדי להקליד את הסיסמה של `elastic` רק פעם אחת בכל לשונית: ‏`read -rs ELASTIC_PASSWORD; export ELASTIC_PASSWORD`.
- **מה המשתמשים מרגישים:** ‏Elasticsearch ממשיך לענות כל הזמן (ה-cluster צהוב בין nodes; זה תקין). ‏Kibana למטה מחלק 7.1 עד סוף חלק 7.2, כמה דקות ועוד ה-migration של ה-saved objects שלו. כל שרת Logstash נעצר לכמה דקות; שולחי Beats מחכים ושולחים שוב, ו-persistent queue שומר את האירועים שלו על הדיסק.
- **זמן:** בערך 15 עד 30 דקות לכל node של Elasticsearch, רובן המתנה ל-shards. מתכננים חצי יום ל-3 nodes, ‏Kibana ו-Logstash, ומודיעים על חלון השבתה של Kibana.

| שרת (שם לדוגמה) | מה הוא מריץ | IP לדוגמה |
| --- | --- | --- |
| es-node1, es-node2, es-node3 | ‏Data nodes של Elasticsearch (כל ה-roles) | 10.0.0.11, 10.0.0.12, 10.0.0.13 |
| kibana1 ‏(kibana2 ...) | Kibana | 10.0.0.21 |
| logstash1 | Logstash | 10.0.0.31 |

ב-cluster שלכם יכולים להיות יותר nodes או roles אחרים: רושמים את כולם ב-`env.sh`, והולכים לפי הסדר ש-`plan.sh` מראה.

## מה משתנה בין 9.3.3 ל-9.5.7

‏`precheck.sh` מחפש כל אחד מאלה ב-cluster שלכם. קוראים את השורות שרלוונטיות אליכם.

| מוצר | שינוי | מה עושים |
| --- | --- | --- |
| Elasticsearch 9.5 | **הצפנת ה-cluster state.** ל-cluster שנוצר לפני 9.5 אין לזה סיסמה אחרי השדרוג. הוא נשאר תקין, אבל יכולות ששומרות סודות ב-cluster state לא יכולות לשמור אותם (HTTP 503) | חלק 6.2: סיסמה אחת לכל node ב-keystore שלו, ואז reload אחד. בלי הפעלה מחדש |
| Elasticsearch 9.4 | ה-`downsample` של ILM כבר לא עושה force merge כברירת מחדל | אם אתם תלויים בזה: ‏`"force_merge_index": true` בפעולת ה-downsample |
| Elasticsearch 9.4, 9.5 | ‏Data streams של time series ‏(TSDB): ה-sequence numbers כבויים (אין `if_seq_no`); מסמכים שנמצאים יותר מ-9 דקות בעתיד נדחים (היה 30) | רק אם יש לכם data streams של TSDB: מגדילים את `index.look_ahead_time` ב-template שלהם אם צריך |
| Elasticsearch 9.4.5 / 9.5.1 | פעולת `allocate` של ILM עם `number_of_replicas` מסירה עכשיו את `auto_expand_replicas` | כלום, אלא אם משלבים את השניים |
| Elasticsearch 9.5 | ‏Cross-cluster search: החרגה (`-index`) משפיעה רק על היעדים שמופיעים לפניה | רק עם remote clusters |
| Elasticsearch 9.4+ (בעיה ידועה) | שאילתת `bool` עם filter של `term` על ערך שלא קיים יכולה להיות איטית | משתמשים ב-`terms` ‏(`{"terms": {"type": ["error"]}}`) ל-filters כאלה |
| Kibana 9.5 | ‏Kibana מופיע בשפת הדפדפן (גרמנית, צרפתית, יפנית, סינית) | ‏`upgrade-kibana.sh` משאיר אותו באנגלית (`KIBANA_KEEP_ENGLISH=yes` ב-`env.sh`) |
| Kibana 9.5 | ‏`GET /api/status` מראה את התשובה המלאה רק למשתמשים עם `cluster:monitor` | כלי ניטור שקוראים לו בלי ההרשאה הזו מקבלים פחות |
| Kibana 9.5.2 | ה-connector של email בודק את ה-certificate של HTTPS proxy | רק עם `xpack.actions.proxyUrl`: סומכים על ה-CA של ה-proxy |
| Kibana 9.4 | ה-API של roles: לכל היותר 100 שמות indices ברשומת הרשאה אחת | מפצלים רשומות גדולות יותר |
| Logstash 9.4 | Java 21 ומעלה (ה-JDK המצורף בסדר) | רק אם `LS_JAVA_HOME` מצביע על Java משלכם |
| Logstash 9.5 | ה-output של Kafka: ‏`partitioner => "default"` או `"uniform_sticky"` לא עולה; ה-plugin ‏`pipe` כבר לא בחבילה | מסירים את שורת ה-partitioner; ל-`pipe`, חבילת plugins אופליין (נספח C) |

‏9.5.7 היא גם גרסת ה-9.5 הראשונה עם התיקון ל-tokenizer ‏`simple_pattern`, והיא כוללת תיקוני אבטחה ל-ES|QL. אם עד שאתם משדרגים Elastic פרסמה patch מאוחר יותר של 9.5, שוקלים אותו: הגרסה היא שורה אחת ב-`env.sh`.

## חלק 1 — הכנת הקבצים (ב-Windows)

### 1.1 בצד של האינטרנט: הורדת החבילות

ב-PowerShell. זה מוריד 7 קבצים ל-`C:\elastic-transfer\elk-rpm-9.5.7` ובודק אותם:

```powershell
$v   = "9.5.7"
$dir = "C:\elastic-transfer\elk-rpm-$v"
New-Item -ItemType Directory -Force $dir | Out-Null
Set-Location $dir
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$ProgressPreference = 'SilentlyContinue'                   # makes the download much faster
$base = "https://artifacts.elastic.co/downloads"
foreach ($p in "elasticsearch", "kibana", "logstash") {
  Invoke-WebRequest "$base/$p/$p-$v-x86_64.rpm"        -OutFile "$p-$v-x86_64.rpm"
  Invoke-WebRequest "$base/$p/$p-$v-x86_64.rpm.sha512" -OutFile "$p-$v-x86_64.rpm.sha512"
}
Invoke-WebRequest "https://artifacts.elastic.co/GPG-KEY-elasticsearch" -OutFile "GPG-KEY-elasticsearch"
Get-ChildItem *.rpm | ForEach-Object {
  $want = (Get-Content "$($_.Name).sha512" -Raw).Split(' ')[0].Trim().ToLower()
  $got  = (Get-FileHash -Algorithm SHA512 $_.FullName).Hash.ToLower()
  "{0}: {1}" -f $_.Name, $(if ($got -eq $want) { "OK" } else { "MISMATCH - download again" })
}
```

צריכות להופיע 3 שורות שמסתיימות ב-`OK`. ‏`GPG-KEY-elasticsearch` אופציונלי (מפתח החתימה הציבורי של Elastic): בלעדיו הסקריפטים עדיין בודקים את ה-checksum של SHA-512.

**רק אם יש לכם plugins** (`precheck.sh` אומר לכם; לרוב ה-clusters אין):

- ‏plugin של Elasticsearch צריך את ה-build שלו ל-9.5.7: ‏`https://artifacts.elastic.co/downloads/elasticsearch-plugins/<name>/<name>-9.5.7.zip`.
- ‏plugin של Kibana צריך את ה-build שלו בדיוק ל-9.5.7, מהספק שלו.
- ‏plugin של Logstash ש-9.5.7 כבר לא כולל (למשל `pipe`), או plugin שהוספתם בעצמכם: חבילה אופליין, נספח C.

### 1.2 הסקריפטים

‏`upgrade-9.3.3-to-9.5.7-bundle-txt.zip`: התיקייה `rhel-vms/upgrade-9.3.3-to-9.5.7` מ-GitHub, שבה כל קובץ מסתיים ב-`.txt` כדי שיעבור העברה שמקבלת רק טקסט. נספח B יוצר אותה.

מעבירים את ה-zip ואת הקבצים שהורדו לתוך ה-air gap.

### 1.3 בתוך ה-air gap: ממלאים את env.sh

מחלצים את ה-zip (לחצן ימני ← **Extract All**). פותחים את `upgrade-9.3.3-to-9.5.7\scripts\env.sh.txt` ב-Notepad ושמים את הערכים שלכם. שומרים על הפורמט: שמות או כתובות IP בסוגריים, מופרדים ברווחים.

```bash
FROM_VERSION=9.3.3
TARGET_VERSION=9.5.7
ES_HOSTS=(10.0.0.11 10.0.0.12 10.0.0.13)     # EVERY Elasticsearch node, as its certificate names it
KIBANA_HOSTS=(10.0.0.21)                     # EVERY Kibana server
LOGSTASH_HOSTS=(10.0.0.31)
SNAPSHOT_REPO=backup                         # your snapshot repository
```

- ‏`ES_HOSTS` חייב לכלול את **כל** ה-nodes של ה-cluster, לפי הכתובת שה-certificate של ה-HTTP שלהם מציין (ה-IP, ב-cluster שנבנה עם `elk-airgap`). הראשון הוא המקום שבו בדיקות ה-cluster רצות.
- ‏`SNAPSHOT_REPO`: השם של ה-snapshot repository שלכם. אם עדיין אין לכם, קוראים עכשיו את 4.1: הוא צריך תיקייה משותפת והפעלה מחדש של כל node, ולכן עושים אותו **לפני** יום השדרוג.
- ‏`ES_CA` נשאר ריק כשה-CA נמצא במקום רגיל (`/etc/elasticsearch/certs/http_ca.crt` ב-nodes, ה-CA שב-`kibana.yml` ב-Kibana, ‏`/etc/logstash/certs/http_ca.crt` או `/opt/elk-airgap/certs/` ב-Logstash). אחרת שמים את הנתיב של ה-CA שחתם על ה-certificates של פורט 9200.

שומרים. ב-`env.sh` אין סיסמאות.

## חלק 2 — שמים את הקבצים בכל שרת (MobaXterm)

**2.1** פותחים לשונית SSH אחת לכל שרת (כל ה-nodes של Elasticsearch, כל שרתי Kibana ו-Logstash) וסוגרים לשוניות אחרות: ‏MultiExec מקליד בכל לשונית פתוחה.

**2.2 העלאה.** בכל לשונית, גוררים לתיקיית הבית (חלונית ה-**Sftp** משמאל):

| לשונית | מה גוררים |
| --- | --- |
| כל node של Elasticsearch | התיקייה `upgrade-9.3.3-to-9.5.7`, ‏`elasticsearch-9.5.7-x86_64.rpm` + `.sha512`, ‏`GPG-KEY-elasticsearch` (אופציונלי), וקבצי ה-`.zip` של ה-plugins שלו אם יש |
| כל שרת Kibana | התיקייה, ‏`kibana-9.5.7-x86_64.rpm` + `.sha512`, ‏`GPG-KEY-elasticsearch` (אופציונלי) |
| כל שרת Logstash | התיקייה, ‏`logstash-9.5.7-x86_64.rpm` + `.sha512`, ‏`GPG-KEY-elasticsearch` (אופציונלי), והחבילה האופליין אם יש |

**2.3 ‏ALL** — ‏MultiExec פועל:

```bash
sudo bash ~/upgrade-9.3.3-to-9.5.7/setup-bundle.sh.txt
```

הוא מחזיר לקבצים את השמות האמיתיים שלהם, מסיר סופי שורה של Windows, מעביר את החבילות ל-`/opt/elk-upgrade/packages`, מעתיק הכול ל-`/opt/elk-upgrade`, ואומר מה הוא מצא:

```
  [OK]   elasticsearch 9.3.3 is installed; the upgrade takes it to 9.5.7
  [OK]   Its package is here: elasticsearch-9.5.7-x86_64.rpm + .sha512
  [OK]   This server is 10.0.0.12 in ES_HOSTS
```

שורת `[WARN]` אומרת מה חסר: מעלים את זה ומריצים שוב את אותה פקודה.

## חלק 3 — בדיקה לפני השדרוג (אפשר יום לפני)

**ALL**, ‏MultiExec פועל:

```bash
sudo -i
cd /opt/elk-upgrade/scripts
read -rs ELASTIC_PASSWORD; export ELASTIC_PASSWORD      # paste the password, Enter
./precheck.sh
```

היא לא משנה כלום. כל שרת בודק את עצמו: הגרסה המותקנת שלו, החבילה החדשה שלו (SHA-512 וחתימה), מקום פנוי, הגדרות שהשדרוג נוגע בהן, plugins. ה-node הראשון של `ES_HOSTS` בודק גם את ה-cluster: תקינות, גרסאות, **סדר השדרוג**, דיסק, archived settings, ‏snapshot, ‏machine learning, ‏deprecations, ואת השינויים של 9.4 ו-9.5 שבטבלה שלמעלה. ב-es-node1 רואים, בין השאר:

```
  [PASS] Health: green
  [PASS] Every node runs 9.3.3
  [INFO] Upgrade order (plan.sh shows it any time):
      #   NODE                     IP               ROLES        VERSION   MASTER  STATE
      1   es-node2                 10.0.0.12        cdfhilmrstw  9.3.3             <- NEXT
      2   es-node3                 10.0.0.13        cdfhilmrstw  9.3.3
      3   es-node1                 10.0.0.11        cdfhilmrstw  9.3.3     elected
```

**מתקנים כל `[FAIL]`.** שורות ה-`[WARN]` הן עצות:

| אזהרה | מה עושים |
| --- | --- |
| אין snapshot ב-24 השעות האחרונות | חלק 4 מצלם אותו ביום השדרוג |
| Archived settings | ‏`finish-es.sh` מציע להסיר אותן אחרי השדרוג |
| ערכתם את `jvm.options` | ‏RPM משאיר את הקובץ שלכם וכותב `jvm.options.rpmnew`. הדרך של Elastic: שמים את השורות שלכם ב-`/etc/elasticsearch/jvm.options.d/heap.options` (או דומה) ומחזירים את ה-`jvm.options` המקורי |
| ‏`cluster.initial_master_nodes` מוגדר | שמים אותו בהערה ב-`elasticsearch.yml` באותו node לפני השדרוג שלו |
| דיסק מעל 85% | קודם מפנים מקום: ‏replica לא יכול לחזור ל-node שנמצא מעל ה-low watermark |
| ‏Deprecation API: פריטים קריטיים | הם נוגעים לגרסה 10, לא לשדרוג הזה |

## חלק 4 — ‏Snapshot ‏(ביום השדרוג, ממש לפני חלק 5)

### 4.1 רק בפעם הראשונה: snapshot repository

‏Repository של filesystem צריך **תיקייה משותפת אחת (NFS)** שמחוברת ב-**אותו נתיב בכל node של Elasticsearch**, שהמשתמש `elasticsearch` יכול לכתוב אליה, ושרשומה ב-`path.repo`. אם עדיין אין לכם repository, עושים את זה **כמה ימים לפני** השדרוג:

1. מחברים את השיתוף בכל node, למשל ב-`/mnt/es-backup`, ומריצים `chown elasticsearch:elasticsearch /mnt/es-backup`.
2. בכל node, מוסיפים ל-`/etc/elasticsearch/elasticsearch.yml`: ‏`path.repo: ["/mnt/es-backup"]`.
3. מפעילים מחדש את ה-nodes **אחד בכל פעם**, ומחכים לירוק ביניהם (`systemctl restart elasticsearch`, ואז `./plan.sh` מראה את התקינות).
4. שמים `SNAPSHOT_DIR=/mnt/es-backup` ב-`env.sh` בכל שרת. ‏`snapshot.sh` רושם את ה-repository בפעם הראשונה.

### 4.2 ‏es-node1 — מצלמים את ה-snapshot

```bash
./snapshot.sh
```

הוא בודק שכל node יכול לכתוב ל-repository, מצלם את `pre-upgrade-9.5.7-<date>` עם כל ה-indices, ה-cluster state וכל ה-feature states ‏(ה-saved objects של Kibana, משתמשים ו-roles), ומחכה שהוא יסתיים:

```
      state SUCCESS, 112 indices, 230 shards (0 failed), 384 s
      feature states: kibana, security, machine_learning, ...
  [PASS] Snapshot pre-upgrade-9.5.7-20261215-0810: SUCCESS. Write its name down: it is your way back
```

רושמים את השם. ‏`./snapshot.sh --list` מראה את ה-snapshots האחרונים.

## חלק 5 — ‏Elasticsearch, ‏node אחד בכל פעם

**מכאן MultiExec כבוי.** כל שלב רץ בלשונית אחת.

### 5.1 כל לשונית — הסדר

```bash
./plan.sh
```

הוא מציג את ה-nodes בסדר שבו משדרגים אותם, עם `<- NEXT` ליד הבא. הסדר של Elastic: ‏data nodes לפי tier, אחר כך שאר ה-nodes שאינם master, אחר כך ה-nodes שהם master-eligible, וה-master הנבחר אחרון.

### 5.2 ה-node הבא — משדרגים אותו

בלשונית של ה-node ש-`plan.sh` מסמן ב-`<- NEXT`:

```bash
./upgrade-es-node.sh --dry-run          # only the checks: this node's turn? cluster ready?
./upgrade-es-node.sh                    # the upgrade; it asks before it stops the node
```

מה הוא עושה: בודק את החבילה, את תקינות ה-cluster ואת הסדר; מפעיל את machine learning upgrade mode אם יש לכם anomaly jobs או datafeeds; משהה את הקצאת ה-replicas ‏(data nodes); עושה flush; עוצר את Elasticsearch; ‏`rpm -U` ‏(ה-`elasticsearch.yml`, ה-`jvm.options.d` וה-keystore שלכם נשארים); משדרג plugins; מפעיל את ה-node; מחכה שהוא יחזור עם 9.5.7; מחזיר את ההקצאה; מחכה ל-shards. רואים:

```
  [PASS] It is es-node2's turn (data node)
  [PASS] Cluster is green
  ...
== Upgrade
  [PASS] Replica allocation paused (the other nodes do not start copying this node's shards)
  [PASS] Flushed (faster recovery)
  [PASS] Elasticsearch stopped
  [PASS] elasticsearch upgraded to 9.5.7 (output: /var/log/elk-upgrade/rpm-elasticsearch-9.5.7-...log)
  [PASS] Elasticsearch started
  waiting for es-node2 to be in the cluster with 9.5.7 ...... ok (64s)
  [PASS] Shard allocation is back on (all)
  waiting for the shards to recover (green, or yellow while versions are mixed) .......... ok (310s)
  [INFO] Cluster is yellow: normal while other nodes still run 9.3.3 (replicas wait for a node with the new version)
  [INFO] Next node: es-node3. Run ./upgrade-es-node.sh on it.
Result: 15 passed, 0 warnings, 0 failed
```

**צהוב באמצע זה תקין.** אי אפשר להקצות replica ל-node שרץ על גרסה ישנה יותר מה-primary שלו, ולכן חלק מה-replicas מחכים עד שיותר nodes ירוצו על 9.5.7. הסקריפט מקבל "צהוב בלי שום דבר שזז". אחרי ה-node האחרון ה-cluster נהיה ירוק.

### 5.3 ה-nodes הבאים

חוזרים על 5.2 בכל node ש-`plan.sh` מסמן ב-`<- NEXT`, עד שהאחרון אומר:

```
  [INFO] That was the last node. Next, on any Elasticsearch node: ./finish-es.sh
```

הסקריפט מסרב ל-node שהתור שלו עוד לא הגיע (`Not es-node1's turn yet. Upgrade these first: ...`), ול-node כשה-shards עדיין מתאוששים מהקודם.

**אם סקריפט נעצר באמצע** (שורת `[ERROR]`): ה-node עלול להיות עצור והקצאת ה-replicas מושהית. מתקנים את הסיבה שהשורה מציינת (לכשל בעלייה: ‏`journalctl -u elasticsearch -n 50` וה-log ב-`/var/log/elasticsearch/`), ואז מריצים שוב `./upgrade-es-node.sh` על אותו node: הוא מסיים את העבודה. אף פעם לא מתחילים את ה-node הבא לפני שהנוכחי אומר `0 failed`.

## חלק 6 — סיום Elasticsearch

### 6.1 ‏es-node1 — סגירת ה-rolling upgrade

```bash
./finish-es.sh
```

הוא בודק שכל node רץ על 9.5.7, מחזיר את הקצאת ה-shards ל-`all`, מחכה ל-**ירוק**, מכבה את machine learning upgrade mode ‏(ה-jobs וה-datafeeds רצים שוב), מציע להסיר archived settings (עונים `y`), ומראה את ה-health report.

### 6.2 הצפנת ה-cluster state

**ALL ES**, ‏MultiExec פועל (רק הלשוניות של Elasticsearch פתוחות, או מקלידים בכל אחת):

```bash
./cluster-state-encryption.sh add
```

הוא שם סיסמה אקראית (`cluster.state.encryption.password.v1`) ו-`cluster.state.encryption.active_password_id = v1` ב-keystore של ה-node. בלי הפעלה מחדש. הסיסמה היא לכל node בנפרד ונשארת רק ב-keystore הזה: אין צורך לרשום אותה.

אחר כך **es-node1**, ‏MultiExec כבוי:

```bash
./cluster-state-encryption.sh reload
```

הוא שואל אם ה-`add` הסתיים בכל ה-nodes שהוא מפרט (`y`), עושה reload ל-secure settings של כל ה-nodes **בבת אחת** (Elastic: אף פעם לא node אחרי node), ובודק כל node:

```
  [PASS] 10.0.0.11: green, active_password_id=v1 metadata_password_id=v1
  [PASS] 10.0.0.12: green, active_password_id=v1 metadata_password_id=v1
  [PASS] 10.0.0.13: green, active_password_id=v1 metadata_password_id=v1
```

**בהמשך, כשמוסיפים node ל-cluster הזה:** מריצים עליו `./cluster-state-encryption.sh add` **לפני** העלייה הראשונה שלו.

## חלק 7 — ‏Kibana

ל-Kibana אין rolling upgrade: ‏Kibana ישן ו-Kibana חדש שרצים יחד עלולים לאבד saved objects. לכן כל שרת Kibana נעצר קודם. **Kibana למטה מ-7.1 עד סוף 7.2.**

### 7.1 כל שרת Kibana — עצירה

‏MultiExec פועל, רק הלשוניות של Kibana:

```bash
./upgrade-kibana.sh stop
```

### 7.2 שרת Kibana אחד, ואז האחרים — שדרוג

kibana1, ‏MultiExec כבוי:

```bash
./upgrade-kibana.sh --dry-run
./upgrade-kibana.sh
```

הוא בודק שכל node של Elasticsearch רץ על 9.5.7 ו-**ששום Kibana אחר לא עונה עם הגרסה הישנה**, ואז משדרג את החבילה (ה-`kibana.yml` וה-keystore שלכם נשארים), משאיר את Kibana באנגלית (9.5 היה הולך לפי שפת הדפדפן), מפעיל את Kibana ומחכה שהוא יהיה **available** עם 9.5.7. העלייה הראשונה עושה migration ל-saved objects: כמה דקות, יותר עם הרבה dashboards. רואים:

```
  [PASS] Kibana on 10.0.0.22 does not answer (stopped)
  ...
  [PASS] Kibana 9.5.7 is available at http://127.0.0.1:5601
```

עם יותר שרתי Kibana: כש-kibana1 אומר available, מריצים `./upgrade-kibana.sh` על האחרים (אפשר יחד).

בדפדפן: פותחים את Kibana, מתחברים, וטוענים מחדש את הדף עם **Ctrl+F5** אם דף נראה לא תקין (קבצים ישנים ב-cache של הדפדפן).

## חלק 8 — ‏Logstash

בכל שרת Logstash, **אחד בכל פעם** (האחרים ממשיכים לקבל אירועים):

```bash
./upgrade-logstash.sh --dry-run
./upgrade-logstash.sh
```

הוא בודק ש-Elasticsearch רץ על 9.5.7 ובודק את ה-pipelines שלכם מול השינויים של 9.5, עוצר את Logstash (הוא מסיים את האירועים שבדרך), משדרג את החבילה (`logstash.yml`, ‏`pipelines.yml`, ‏`conf.d` וה-keystore נשארים), מתקין את חבילת ה-plugins האופליין שלכם אם יש, **בודק את ההגדרות של כל pipeline**, מפעיל את Logstash ומחכה שכל pipeline ירוץ.

אם בדיקת ההגדרות נכשלת, ‏Logstash נשאר עצור: השורה שהוא מדפיס מציינת את הקובץ ואת הבעיה. מתקנים ומריצים שוב את הסקריפט.

## חלק 9 — בדיקות אחרונות

**ALL**, ‏MultiExec פועל:

```bash
./postcheck.sh
```

**מסתיים כשכל לשונית אומרת `0 failed`.** ה-node הראשון של `ES_HOSTS` בודק גם את ה-cluster: כל node על 9.5.7, ירוק, הקצאה פועלת, ‏ML upgrade mode כבוי, ‏model deployments במצב started (למשל E5), הצפנת ה-cluster state בכל node, ה-health report.

אחר כך ב-Kibana:

- **Discover:** אירועים חדשים מגיעים מ-Logstash (מסתכלים על 15 הדקות האחרונות).
- **Stack Management → License Management:** הרישיון עדיין שם.
- אם אתם משתמשים בחיפוש סמנטי עם E5, ב-**Dev Tools**: ‏`POST _inference/text_embedding/e5` עם `{"input": "test"}` עונה עם וקטור.

שולחי Beats ו-Elastic Agent ממשיכים לעבוד עם 9.5.7: משדרגים אותם אחר כך, בקצב שלכם.

## פתרון תקלות

ה-logs:

```bash
tail -n 100 /var/log/elasticsearch/es-prod.log      # your cluster's name .log
journalctl -u elasticsearch -n 50              # or kibana, logstash
tail -n 50 /var/log/kibana/kibana.log
tail -n 50 /var/log/logstash/logstash-plain.log
ls /var/log/elk-upgrade/                       # rpm output, plugin installs, Logstash config tests
```

| מה רואים | למה | מה עושים |
| --- | --- | --- |
| `$'\r': command not found` | סופי שורה של Windows | ‏`sudo bash ~/upgrade-9.3.3-to-9.5.7/setup-bundle.sh.txt` שוב |
| `None of ES_HOSTS in env.sh is this server` | כתובת חסרה או שגויה ב-`ES_HOSTS` | מתקנים את `/opt/elk-upgrade/scripts/env.sh` בכל שרת |
| `SHA-512 does NOT match` | החבילה הגיעה פגומה | מעלים אותה שוב |
| ‏`rpm -K` מזהיר על החתימה, או `NOKEY` | ‏RHEL 9 דוחה את המפתח של Elastic שחתום ב-SHA-1 | כלום: בדיקת ה-SHA-512 מגינה על החבילה |
| `Not es-node1's turn yet` | הסדר: ה-master הנבחר אחרון | ‏`./plan.sh`, ומשדרגים את ה-node שמסומן ב-`<- NEXT` |
| `Shards are still recovering from the last node` | ה-shards של ה-node הקודם עדיין זזים | מחכים: ‏`./plan.sh` עד 0 initializing ו-0 relocating |
| ה-node לא עולה אחרי `rpm -U` | בדרך כלל הגדרה ב-`elasticsearch.yml` או ב-`jvm.options` | ה-`ERROR` הראשון ב-log מציין אותה. משווים לקובץ ה-`.rpmnew`. אחר כך `./upgrade-es-node.sh` שוב |
| מחכים ל-shards הרבה זמן | ‏shards גדולים מועתקים ברשת | ‏`GET _cat/recovery?active_only=true&v` ב-Dev Tools (או ב-node עם curl). בטוח לחכות |
| צהוב אחרי ה-node האחרון | אי אפשר להקצות replica | ‏`GET _cluster/allocation/explain` מציין את הסיבה (לעיתים קרובות דיסק מעל 85%) |
| `Kibana on X still runs 9.3.3` | ‏Kibana אחר עדיין רץ | ‏`./upgrade-kibana.sh stop` שם |
| ‏Kibana: ‏`Kibana server is not ready yet` הרבה זמן | ה-migration של ה-saved objects עדיין רץ, או שנכשל | ‏`tail -f /var/log/kibana/kibana.log`. לא מפעילים Kibana ישן. ‏Migration שנכשל: ה-log מציין את האובייקט; מפעילים מחדש את Kibana אחרי התיקון |
| ‏Logstash: ‏`kafka ... partitioner` | הוסר ב-9.5 | מסירים את שורת ה-`partitioner` מה-output הזה |
| ‏Logstash: ‏`Couldn't find any output plugin named 'pipe'` | ה-plugin יצא מהחבילה ב-9.5 | חבילה אופליין (נספח C), ואז `./upgrade-logstash.sh` שוב |
| ‏`cluster_state_encryption` צהוב | ל-node חסרה הסיסמה, או שה-reload לא הגיע אליו | ‏`./cluster-state-encryption.sh add` על ה-node הזה, ואז `reload` |
| ‏HTTP 503 כששומרים סוד של connector או data source | עדיין אין סיסמה להצפנת ה-cluster state | חלק 6.2 |

## הדרך חזרה

**אי אפשר להוריד גרסה** של Elasticsearch. לפני ה-node הראשון, עצירה לא עולה כלום. אחרי שה-node הראשון רץ על 9.5.7:

- **התשובה הרגילה היא קדימה:** מתקנים את מה שנכשל ומסיימים את השדרוג. ‏Elastic תומכת במצב המעורב רק במהלך השדרוג, ולכן לא משאירים את ה-cluster באמצע הדרך לזמן רב.
- **דרך חזרה אמיתית** פירושה cluster ‏9.3.3 חדש (תיקיות מידע ריקות, ה-RPMs של 9.3.3), ואז שחזור ה-snapshot של חלק 4 לתוכו: ‏`POST _snapshot/backup/<name>/_restore` עם `"include_global_state": true`. כל מה שנכתב אחרי ה-snapshot אובד, אלא אם השולחים יכולים לשלוח אותו שוב.
- **רק Kibana נכשל** (ה-cluster בסדר): ה-saved objects של Kibana נמצאים ב-Elasticsearch. מתקנים את הסיבה לפי `kibana.log` ומפעילים שוב את Kibana 9.5.7. כדי לחזור ל-saved objects הישנים, משחזרים מה-snapshot רק את ה-feature state ‏`kibana`, כשכל ה-Kibana עצורים.
- **רק Logstash נכשל:** ה-pipelines שלו הם קבצים, ולכן `rpm -Uvh --oldpackage logstash-9.3.3-x86_64.rpm` מחזיר את הגרסה הישנה (שומרים את ה-RPM של 9.3.3 עד שהשדרוג מסתיים). ‏Elastic לא מתעדת הורדת גרסה של Logstash: עם persistent queue, קודם נותנים לו להתרוקן (`queue.drain: true`), ומנסים את זה על שרת בדיקה.

## נספח A — הסקריפטים

| סקריפט | איפה | מה הוא עושה |
| --- | --- | --- |
| `setup-bundle.sh` | כל שרת | שמות קבצים אמיתיים, סופי שורה של Linux, חבילות לתוך `packages/`, הכול ל-`/opt/elk-upgrade` |
| `precheck.sh` | כל שרת | קריאה בלבד. השרת הזה: גרסה, חבילה חדשה, מקום, הגדרות, plugins, ‏pipelines של Logstash. ב-node הראשון של `ES_HOSTS`: ה-cluster, סדר השדרוג, והשינויים של 9.4/9.5. ‏`./precheck.sh cluster` בודק רק את ה-cluster, מכל מקום |
| `snapshot.sh` | node אחד של Elasticsearch | רושם את ה-repository בפעם הראשונה, בודק אותו, מצלם את `pre-upgrade-<version>-<date>` ומחכה לו. ‏`--list` מראה את האחרונים |
| `plan.sh` | כל שרת | קריאה בלבד: סדר ה-nodes, אילו הסתיימו, מי הבא, תקינות, הקצאה, ‏ML upgrade mode, שרתי Kibana |
| `upgrade-es-node.sh` | כל node של Elasticsearch, לפי הסדר | ‏Rolling upgrade של ה-node הזה. ‏`--dry-run` רק בודק, ‏`--yes` לא שואל |
| `finish-es.sh` | node אחד של Elasticsearch | אחרי ה-node האחרון: הקצאה, ירוק, כיבוי ML upgrade mode, ‏archived settings, ‏health report |
| `cluster-state-encryption.sh` | כל node של Elasticsearch | ‏`add` בכל node, ‏`reload` פעם אחת, ‏`check` מתי שרוצים |
| `upgrade-kibana.sh` | כל שרת Kibana | קודם `stop` בכולם, ואז השדרוג בכל אחד |
| `upgrade-logstash.sh` | כל שרת Logstash | שדרוג, חבילת plugins אופליין, בדיקת הגדרות, הפעלה |
| `postcheck.sh` | כל שרת | קריאה בלבד: הכול אחרי השדרוג |
| `lib.sh` | — | פונקציות עזר משותפות |

ב-PDF של ה-runbook הזה יש כל סקריפט במלואו (נספח D), לקריאה בתוך ה-air gap. מוסכמות: כל בדיקה מדפיסה `[PASS]`, ‏`[WARN]` או `[FAIL]`; ‏exit code ‏0 אומר שאין FAIL. הסקריפטים צריכים רק את מה שיש ב-RHEL 9: ‏bash, ‏curl, ‏openssl וה-Python 3 של `dnf`. סיסמאות אף פעם לא עוברות בשורת פקודה, ולכן אף פעם לא מופיעות ב-`ps`.

## נספח B — יצירת חבילת ה-txt. מ-GitHub

כשהסקריפטים משתנים ב-git: ב-GitHub, ‏**Code → Download ZIP**, מחלצים ל-Downloads, ואז ב-PowerShell:

```powershell
$src = "$HOME\Downloads\elasticsearch-main\rhel-vms\upgrade-9.3.3-to-9.5.7"
$out = "C:\elastic-transfer\upgrade-9.3.3-to-9.5.7"
Remove-Item $out -Recurse -Force -ErrorAction SilentlyContinue
Copy-Item $src $out -Recurse
Get-ChildItem $out -Recurse -Force -File -Filter '.*' | Remove-Item     # .shellcheckrc and similar
Remove-Item "$out\pdf" -Recurse -Force -ErrorAction SilentlyContinue   # the PDFs travel alone
Get-ChildItem $out -Recurse -File -Include *.sh, *.md | Rename-Item -NewName { $_.Name + ".txt" }
Copy-Item "$out\scripts\env.example.sh.txt" "$out\scripts\env.sh.txt"
Compress-Archive $out "C:\elastic-transfer\upgrade-9.3.3-to-9.5.7-bundle-txt.zip" -Force
```

## נספח C — חבילת plugins אופליין ל-Logstash

צריך אותה רק כש-`precheck.sh` אומר ש-plugin לא נמצא בחבילה של 9.5.7 (למשל `pipe`, שיצא מהחבילה ב-9.5, או plugin שהתקנתם בעצמכם). במחשב Linux **עם אינטרנט**, עם Logstash 9.5.7 מחולץ מה-`.tar.gz` ‏(`https://artifacts.elastic.co/downloads/logstash/logstash-9.5.7-linux-x86_64.tar.gz`):

```bash
cd logstash-9.5.7
bin/logstash-plugin install logstash-output-pipe                  # the plugins you need
bin/logstash-plugin prepare-offline-pack --output /tmp/logstash-offline-plugins-9.5.7.zip logstash-output-pipe
```

מעבירים פנימה את `logstash-offline-plugins-9.5.7.zip`, ומעלים אותו לתיקיית הבית של שרת ה-Logstash לפני חלק 2.3: ‏`setup-bundle.sh` שם אותו ב-`packages/plugins/`, ו-`upgrade-logstash.sh` מתקין אותו אחרי החבילה.

## מקורות

- [Elastic: שדרוג Elasticsearch ‏(rolling upgrade)](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/elasticsearch)
- [Elastic: תכנון השדרוג](https://www.elastic.co/docs/deploy-manage/upgrade/plan-upgrade) ו-[הכנה לשדרוג](https://www.elastic.co/docs/deploy-manage/upgrade/prepare-to-upgrade)
- [Elastic: מסלולי שדרוג (אפשר להגיע לגרסה מאוחרת מכל גרסה מוקדמת שיצאה לפניה)](https://www.elastic.co/docs/deploy-manage/upgrade)
- [Elastic: שדרוג Kibana](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/kibana)
- [Elastic: שדרוג רכיבי ingest](https://www.elastic.co/docs/deploy-manage/upgrade/ingest-components) ו-[שדרוג Logstash עם package managers](https://www.elastic.co/docs/reference/logstash/upgrading-using-package-managers)
- [Elastic: הצפנת ה-cluster state ‏(9.5+)](https://www.elastic.co/docs/reference/elasticsearch/cluster-state-encryption-key)
- [Elastic: ה-breaking changes של Elasticsearch](https://www.elastic.co/docs/release-notes/elasticsearch/breaking-changes) וה-[known issues](https://www.elastic.co/docs/release-notes/elasticsearch/known-issues)
- [Elastic: ה-breaking changes של Kibana](https://www.elastic.co/docs/release-notes/kibana/breaking-changes)
- [Elastic: ה-breaking changes של Logstash](https://www.elastic.co/docs/release-notes/logstash/breaking-changes)
- [Elastic: ‏Reload secure settings](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-nodes-reload-secure-settings) ו-[elasticsearch-keystore](https://www.elastic.co/docs/reference/elasticsearch/command-line-tools/elasticsearch-keystore)
