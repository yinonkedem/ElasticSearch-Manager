---
topic: פריסת cluster
---

# Runbook: ‏Elasticsearch, ‏Kibana ו-Logstash על שרתי RHEL ‏(air-gapped)

נכתב ב-2026-12-06, פושט ב-2026-12-08, certificates משלכם והעברת המידע נוספו ב-2026-12-09. לגרסה 9.3.3. הגרסה היא שורה אחת ב-`env.sh`, כך שאותם שלבים מתקינים גם גרסה מאוחרת יותר. מבוסס על [המדריך להתקנה self-managed](https://www.elastic.co/docs/deploy-manage/deploy/self-managed/tutorial-self-managed-install) של Elastic.

## איך זה עובד (קוראים פעם אחת)

- עובדים ממחשב ה-Windows שלכם ב-**MobaXterm**, עם **לשונית SSH אחת לכל שרת**. השרתים לא צריכים SSH זה לזה.
- **אותה תיקייה** נכנסת לכל 5 השרתים, ב-`/opt/elk-airgap`. קובץ אחד בה, `env.sh`, מפרט את 5 השרתים שלכם. כל סקריפט קורא אותו ומבין לבד על איזה שרת הוא רץ.
- כל שלב למטה אומר **איפה** מקלידים אותו: שם של שרת, או **ALL 5**. ל-ALL 5, מפעילים את הכפתור **MultiExec** של MobaXterm: מה שמקלידים הולך אז לכל הלשוניות הפתוחות בבת אחת.
- כל סקריפט מסתיים בשורה כמו `Result: 14 passed, 1 warnings, 0 failed`. **ממשיכים רק כשכתוב `0 failed`.** שורת `[FAIL]` אומרת מה לא בסדר: מתקנים ומריצים שוב את אותה פקודה. הרצה של סקריפט פעמיים תמיד בטוחה.

| שרת (שם לדוגמה) | מה הוא מריץ | IP לדוגמה |
| --- | --- | --- |
| es-node1 | ‏Elasticsearch, ה-node שמתחיל את ה-cluster | 10.0.0.11 |
| es-node2 | Elasticsearch | 10.0.0.12 |
| es-node3 | Elasticsearch | 10.0.0.13 |
| kibana1 | ‏Kibana (ממשק ה-web) | 10.0.0.21 |
| logstash1 | ‏Logstash (מקבל logs ומעביר אותם ל-Elasticsearch) | 10.0.0.31 |

## חלק 1 — הכנת הקבצים (ב-Windows)

### 1.1 בצד של האינטרנט: משיגים 2 דברים

**החבילה:** ‏`elk-airgap-bundle-txt.zip`. כל קובץ בה מסתיים ב-`.txt`, כך שהיא עוברת מערכת העברה שמקבלת רק טקסט. נספח C מראה איך ליצור אותה מ-GitHub אחרי שהסקריפטים משתנים.

**החבילות של Elastic:** ב-PowerShell, זה מוריד 7 קבצים ל-`C:\elastic-transfer\elk-rpm-9.3.3` ובודק אותם:

```powershell
$v   = "9.3.3"                                             # the version you want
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

צריכות להופיע 3 שורות שמסתיימות ב-`OK`. מעבירים את ה-zip ואת 7 הקבצים לתוך ה-air gap.

מה הם 7 הקבצים: 3 חבילות (`.rpm`), ‏3 קבצי checksum ‏(`.rpm.sha512`) שמוכיחים שכל חבילה הגיעה שלמה, ו-`GPG-KEY-elasticsearch`. האחרון הוא מפתח החתימה הציבורי של Elastic, קובץ טקסט קטן של בערך 2 KB. איתו, ההתקנה בודקת גם ש-Elastic חתמה על החבילה. הוא **אופציונלי**: בלעדיו הסקריפטים מראים `[WARN]` ועדיין בודקים את ה-checksum של SHA-512. אם מנגנון ההעברה מקבל רק קבצי `.txt`, משנים את שמו ל-`GPG-KEY-elasticsearch.txt` (ואת קבצי ה-checksum ל-`...rpm.sha512.txt`): ‏`setup-bundle.sh` מחזיר להם את השמות.

### 1.2 בתוך ה-air gap: ממלאים את env.sh

1. לחצן ימני על `elk-airgap-bundle-txt.zip` ← **Extract All**. מתקבלת תיקייה `elk-airgap`.
2. פותחים את `elk-airgap\scripts\env.sh.txt` ב-Notepad ומשנים את השורות האלה לערכים שלכם. שומרים על אותו פורמט: שמות וכתובות IP בסוגריים, מופרדים ברווחים, באותו סדר.

   ```bash
   ELASTIC_VERSION=9.3.3
   CLUSTER_NAME=es-prod
   ES_NAMES=(es-node1 es-node2 es-node3)        # any names you like for the 3 nodes
   ES_IPS=(10.0.0.11 10.0.0.12 10.0.0.13)       # their IPs, same order; the FIRST one starts the cluster
   KIBANA_NAME=kibana1
   KIBANA_IP=10.0.0.21
   LOGSTASH_NAME=logstash1
   LOGSTASH_IP=10.0.0.31
   ```

   שתי שורות אופציונליות: ‏`ES_DATA_DIR` אם ל-Elasticsearch יש דיסק מידע משלו שמחובר (למשל `/data/elasticsearch`; כדי לשנות אותו אחרי ההתקנה, ראו "העברת המידע לתיקייה אחרת"), ו-`ES_SNAPSHOT_DIR` לתיקיית NFS משותפת שמחוברת באותו נתיב ב-3 ה-nodes (גיבויים; נדרשת לפני שדרוגים). את השאר משאירים כמו שהוא.
3. שומרים. ב-`env.sh` יש רק שמות וכתובות IP, בלי סיסמאות.

## חלק 2 — שמים את הקבצים ב-5 השרתים (MobaXterm)

**2.1 פותחים 5 לשוניות**, חיבור SSH אחד לכל שרת, וסוגרים כל לשונית אחרת: ‏MultiExec מקליד בכל לשונית פתוחה.

**2.2 העלאה.** בכל לשונית, חלונית ה-**Sftp** משמאל מראה את תיקיית הבית שלכם בשרת הזה. גוררים אליה מ-Windows Explorer:

| לשונית | מה גוררים |
| --- | --- |
| es-node1, es-node2, es-node3 | התיקייה `elk-airgap`, ‏`elasticsearch-9.3.3-x86_64.rpm`, ‏`elasticsearch-9.3.3-x86_64.rpm.sha512`, ‏`GPG-KEY-elasticsearch` (אופציונלי) |
| kibana1 | התיקייה `elk-airgap`, ‏`kibana-9.3.3-x86_64.rpm`, ‏`kibana-9.3.3-x86_64.rpm.sha512`, ‏`GPG-KEY-elasticsearch` (אופציונלי) |
| logstash1 | התיקייה `elk-airgap`, ‏`logstash-9.3.3-x86_64.rpm`, ‏`logstash-9.3.3-x86_64.rpm.sha512`, ‏`GPG-KEY-elasticsearch` (אופציונלי) |

**2.3 ‏ALL 5** — מפעילים את **MultiExec**, ואז מקלידים:

```bash
sudo bash ~/elk-airgap/setup-bundle.sh.txt
```

הוא מחזיר לקבצים את השמות בלי `.txt`, מסיר סופי שורה של Windows, מעביר את החבילות ל-`/opt/elk-airgap/packages`, מעתיק הכול ל-`/opt/elk-airgap`, ואומר על איזה שרת הוא נמצא. בכל לשונית צריך להופיע:

```
  [OK]   This server is es-node2 (10.0.0.12): Elasticsearch node 2 of 3
  [OK]   Its package is here: elasticsearch-9.3.3-x86_64.rpm + .sha512
  [OK]   GPG-KEY-elasticsearch is here: the install also checks Elastic's signature
Ready. Next:
```

אם לשונית אומרת `None of this server's IPs ... is in env.sh`, יש IP שגוי ב-`env.sh`. מתקנים אותו עם `sudo vi /opt/elk-airgap/scripts/env.sh` **בכל 5 השרתים**, כי הקובץ חייב להיות זהה בכל מקום.

## חלק 3 — התקנה

### 3.1 ‏ALL 5 — בדיקת השרתים

‏MultiExec נשאר פועל:

```bash
sudo -i
cd /opt/elk-airgap/scripts
./preflight.sh
```

הוא רק קורא, ולא משנה כלום. מתקנים כל `[FAIL]`. שורות `[WARN]` הן עצות: אזהרות על swap ועל `vm.max_map_count` מתוקנות בשלב הבא.

### 3.2 ‏ALL 5 — הכנת השרתים

```bash
./prepare-os.sh
```

הוא פותח ב-firewall את הפורטים שכל שרת צריך. ב-nodes של Elasticsearch הוא גם מכבה את ה-swap ומגדיר את `vm.max_map_count`.

### 3.3 ‏ALL 5 — בדיקת הרשת

```bash
./check-network.sh
```

כל שרת מנסה כל פורט שהוא יצטרך. עדיין שום דבר לא מותקן, ולכן `REFUSED` זה **טוב**: השרת השני ענה. ‏`NOROUTE` או `TIMEOUT` זו חסימה: מריצים `./prepare-os.sh` על השרת שהוא מציין, או מבקשים מצוות הרשת לפתוח את הדרך הזו.

**עכשיו מכבים את MultiExec.** השלבים הבאים רצים על שרת אחד בכל פעם.

### 3.4 ‏es-node1 — הפעלת ה-cluster

```bash
./install-elasticsearch.sh
```

זה לוקח כמה דקות. בסוף הוא מראה שני דברים. מעתיקים את שניהם ל-Notepad במחשב שלכם:

- **הסיסמה של elastic** ‏(`Password of the elastic user: ...`). זו סיסמת ה-admin של כל ה-cluster, והיא לא שמורה בשום מקום אחר: שמים אותה בכספת הסיסמאות שלכם. כל שלב בהמשך מבקש אותה.
- **ה-fingerprint של ה-CA של ה-cluster** (שורה ארוכה של `AB:CD:12:...`). ‏Kibana ו-Logstash מבקשים להשוות אותו ב-3.8 וב-3.9.

### 3.5 ‏es-node1, ואז es-node2 — הוספת node 2

בלשונית של **es-node1**:

```bash
./node-token.sh
```

מעתיקים את שורת ה-token הארוכה שהוא מדפיס. אחר כך בלשונית של **es-node2**:

```bash
./install-elasticsearch.sh
```

1. הוא מתקין את החבילה. מתעלמים מהסיסמה שההתקנה הזו מדפיסה: ה-node הזה ישתמש בסיסמה של ה-cluster.
2. הוא מבקש את ה-token: מדביקים אותו ולוחצים Enter. ‏(מה שמדביקים בשאלה של סיסמה או token לא מופיע על המסך.)
3. הוא שואל `Do you want to continue with the reconfiguration process [y/N]`: מקלידים `y`.
4. הוא מבקש את הסיסמה של elastic: מדביקים את זו מ-3.4.

הוא מסתיים ברשימת ה-nodes ב-cluster, עכשיו 2.

### 3.6 ‏es-node1, ואז es-node3 — הוספת node 3

כמו 3.5: ‏`./node-token.sh` ב-es-node1 בשביל token **חדש** (כל token עובד ל-node אחד, ל-30 דקות), ואז `./install-elasticsearch.sh` ב-es-node3.

### 3.7 ‏es-node1 — סיום ה-cluster

```bash
./finish-cluster.sh
```

הוא בודק שכל 3 ה-nodes הצטרפו, סוגר את הגדרת ההפעלה הראשונה, ומדפיס את בדיקת ה-cluster המלאה. צריך להופיע:

```
  [PASS] Health: green
  [PASS] 3 nodes
  [PASS] es-node1     10.0.0.11       9.3.3    cdfhilmrstw  heap 7.8gb  of 15.6gb RAM  <- elected master
  [PASS] es-node2     10.0.0.12       9.3.3    cdfhilmrstw  heap 7.8gb  of 15.6gb RAM
  [PASS] es-node3     10.0.0.13       9.3.3    cdfhilmrstw  heap 7.8gb  of 15.6gb RAM
  ...
Result: ... 0 failed
```

‏`cdfhilmrstw` אומר שלכל node יש את כל ה-roles.

### 3.8 ‏kibana1 — התקנת Kibana

```bash
./install-kibana.sh
```

1. הוא מראה את ה-fingerprint של ה-CA שה-cluster מציג ושואל `Is it the same?`. משווים לזה מ-3.4. אם זהה: מקלידים `y`.
2. הוא מבקש את הסיסמה של elastic: מדביקים אותה.
3. העלייה הראשונה של Kibana לוקחת 1–3 דקות. הסקריפט מחכה, ואז מריץ את הבדיקות של Kibana.

פותחים את `http://<KIBANA_IP>:5601` בדפדפן ומתחברים כ-`elastic`.

### 3.9 ‏logstash1 — התקנת Logstash

```bash
./install-logstash.sh
```

אותן שתי שאלות כמו ב-3.8. בדיקת ההגדרות לוקחת בערך דקה. בסוף, הסקריפט שולח אירוע בדיקה דרך Logstash ומוצא אותו ב-Elasticsearch:

```
  [PASS] The test event is in Elasticsearch (data stream logs-logstash-default)
```

### 3.10 ‏ALL 5 — בדיקה אחרונה

‏MultiExec פועל:

```bash
./check.sh
```

כל שרת בודק את השירות שלו ואת כל ה-cluster. הוא מבקש את הסיסמה של elastic: מדביקים אותה פעם אחת ו-MultiExec שולח אותה לכל 5 הלשוניות (אם לשונית עדיין מחכה, מדביקים גם שם). **מסתיים כשכל 5 הלשוניות אומרות `0 failed`.**

## חלק 4 — שליחת logs

**מפנים שולח Beats ל-Logstash.** ב-`filebeat.yml` ‏(Winlogbeat ו-Metricbeat משתמשים באותו בלוק):

```yaml
output.logstash:
  hosts: ["<LOGSTASH_IP>:5044"]
# and comment out the whole output.elasticsearch section: Beats send to one output only
```

אחר כך בשולח: ‏`filebeat test output`.

**רואים אותם ב-Kibana:** ‏**Discover → Create a data view**, שם `logs-logstash`, ‏index pattern ‏`logs-logstash-*`, שדה זמן `@timestamp`.

**pipeline משלכם ל-Logstash:** עורכים את `/etc/logstash/conf.d/main.conf` ב-logstash1, ואז `systemctl restart logstash` ו-`./check.sh`.

## חלק 5 — certificates משלכם ל-Elasticsearch (אופציונלי)

אחרי החלק הזה, פורט 9200 מציג את ה-certificates של הארגון שלכם, כך שכל מחשב שסומך על ה-CA שלכם סומך גם על Elasticsearch. פורט 9300, בין ה-nodes, נשאר עם ה-certificates האוטומטיים: רק 3 ה-nodes רואים אותו. ‏Kibana בדפדפן נשאר `http://`.

**מה צריך:**

- **קובץ PFX אחד לכל node של Elasticsearch** ‏(`.pfx` או `.p12`), עם הסיסמה שלו. הוא מחזיק את ה-private key של ה-node ו-certificate שמציין את ה-IP של ה-node (גם שם DNS בסדר).
- **ה-certificate של ה-CA שלכם**: ה-root CA, ועוד ה-intermediate CA אם יש ל-certificates שלכם כזה, כ-`.cer`, ‏`.crt` או `.pem`. אם אין לכם אותו כקובץ, ה-PFX מכיל אותו לעיתים קרובות: שלב 5.2 שומר אותו בשבילכם.

**הסדר**, כדי ששום דבר לא יאבד את החיבור שלו: קודם כל 5 השרתים לומדים לסמוך על ה-CA שלכם ליד ה-CA של ה-cluster עצמו. אחר כך ה-nodes מתחלפים, אחד בכל פעם.

### 5.1 העלאה

**שרתים שהוגדרו לפני 2026-12-09 צריכים קודם את הסקריפטים החדשים יותר.** מעלים את תיקיית `elk-airgap` החדשה לכל 5 השרתים, כמו ב-2.2, ומריצים `sudo bash ~/elk-airgap/setup-bundle.sh.txt` בכל 5. כל שרת שומר את ה-`env.sh` שלו, כל עוד לא ערכתם את `env.sh.txt` בתיקייה החדשה.

אחר כך:

| לשונית | מה גוררים לתיקיית הבית |
| --- | --- |
| es-node1, es-node2, es-node3 | קובץ ה-PFX **של ה-node הזה עצמו**, וקובץ ה-CA שלכם |
| kibana1, logstash1 | קובץ ה-CA שלכם |

אם מנגנון ההעברה מקבל רק קבצי `.txt`, מוסיפים `.txt` לשמות ומורידים אותו בשרת, למשל `mv ~/root-ca.cer.txt ~/root-ca.cer`.

### 5.2 ‏es-node1 — מסתכלים על PFX (אופציונלי, לא משנה כלום)

```bash
cd /opt/elk-airgap/scripts
./use-own-cert.sh check ~/es-node1.pfx
```

הוא מבקש את הסיסמה של ה-PFX, ואז מראה מה ה-certificate מציין, מי הנפיק אותו, עד מתי הוא בתוקף, והאם הוא מציין את ה-IP של ה-node הזה. אם הקובץ מכיל certificates של CA, הוא שומר אותם ב-`/opt/elk-airgap/certs/ca-from-pfx.crt`. אין לכם קובץ CA משלכם? מורידים את הקובץ הזה בחלונית ה-Sftp של MobaXterm, ומשתמשים בו כקובץ ה-CA שלכם ב-5.1 וב-5.3.

### 5.3 ‏ALL 5 — סומכים על ה-CA שלכם

‏MultiExec פועל, כ-root, מ-`/opt/elk-airgap/scripts`:

```bash
./use-own-cert.sh trust ~/root-ca.cer
```

משתמשים בשם של קובץ ה-CA שלכם. עם intermediate CA, מפרטים את שניהם: ‏`./use-own-cert.sh trust ~/root-ca.cer ~/issuing-ca.cer`. ב-kibana1 וב-logstash1 הוא מפעיל מחדש את השירות פעם אחת כדי לטעון את ה-CA שלכם, ומחכה שהוא יחזור (Kibana לוקח 1–3 דקות). כל לשונית חייבת להסתיים ב-`0 failed`.

### 5.4 כל node של Elasticsearch, אחד בכל פעם — מעבר

‏MultiExec כבוי. בלשונית של **es-node2**:

```bash
./use-own-cert.sh install ~/es-node2.pfx
```

1. הוא מבקש את הסיסמה של ה-PFX, ואז בודק את ה-certificate: ה-node הנכון, חתום על ידי ה-CA שלכם, עדיין בתוקף. קובץ של node אחר נדחה.
2. הוא מבקש את הסיסמה של elastic, ושואל אם ה-`trust` הסתיים בכל השרתים: מקלידים `y`.
3. הוא שומר את ה-PFX בתור `/etc/elasticsearch/certs/own/http.p12`, שם את הסיסמה שלו ב-keystore של Elasticsearch, מפעיל מחדש את ה-node, ובודק שפורט 9200 מציג עכשיו את ה-certificate שלכם. אם Elasticsearch דוחה את ה-certificate, הסקריפט מחזיר את ה-node לבד ל-certificate האוטומטי ומראה לכם את הסיבה.
4. הוא שואל אם למחוק את ה-PFX שהועלה מתיקיית הבית שלכם. הוא מחזיק את ה-private key, והסקריפט שומר עותק משלו: מקלידים `y`.

מחכים ל-`Cluster is green`, ואז עושים אותו דבר בלשונית של **es-node3**, ואז **es-node1**.

### 5.5 ‏ALL 5 — בדיקה

```bash
./check.sh
```

כל הלשוניות `0 failed`. שורות ה-TLS מאמתות עכשיו את ה-certificates שלכם, ושורת ה-certificate מראה מתי הם פגים.

**בהמשך:**

- **חידוש:** כמו 5.4 עם ה-PFX החדש, ‏node אחד בכל פעם.
- **חזרה ל-certificate האוטומטי** על node: ‏`./use-own-cert.sh undo` שם.
- **הוספת node** ל-cluster: ‏`node-token.sh` צריך את ה-certificate האוטומטי ב-es-node1. מריצים שם `./use-own-cert.sh undo`, יוצרים את ה-token, ואז מתקינים שוב את ה-certificate שלכם.

## העברת המידע לתיקייה אחרת (למשל /data/elasticsearch)

הסקריפט מעביר את המידע של כל node בשבילכם, ‏node אחד בכל פעם, בזמן ששני האחרים ממשיכים להריץ את ה-cluster.

1. **ב-3 ה-nodes של Elasticsearch,** בודקים שדיסק המידע מחובר: ‏`findmnt /data` צריך להראות אותו. אחרת המידע ינחת על דיסק המערכת (גם הסקריפט מזהיר על זה).
2. **ALL 5, ‏MultiExec פועל, כ-root:** משנים את `ES_DATA_DIR` ב-`env.sh`, שחייב להישאר זהה בכל 5 השרתים:
   ```bash
   sed -i 's|^ES_DATA_DIR=.*|ES_DATA_DIR=/data/elasticsearch|' /opt/elk-airgap/scripts/env.sh
   ```
   משנים גם את `env.sh.txt` במחשב ה-Windows שלכם, כדי שהעלאה מאוחרת יותר תשמור עליו.
3. **MultiExec כבוי. בלשונית של es-node2:**
   ```bash
   cd /opt/elk-airgap/scripts
   ./install-elasticsearch.sh
   ```
   הוא מוצא את המידע בתיקייה הישנה, בודק את המקום הפנוי ושה-cluster ירוק, ושואל `Move it now?`: מקלידים `y`. הוא משהה את הקצאת ה-replicas, עוצר את Elasticsearch, מעתיק את המידע, מפעיל את ה-node על התיקייה החדשה, מחזיר את ההקצאה, ומחכה לירוק. אחר כך הוא שואל אם למחוק את העותק הישן: מקלידים `y` (או `n` כדי לשמור אותו בינתיים כגיבוי).
4. **עושים אותו דבר ב-es-node3, ואז ב-es-node1.** מחכים לירוק בין nodes.

הסקריפט אף פעם לא מפעיל node על תיקייה ריקה כשה-node הזה כבר רץ בעבר: הוא עוצר ואומר לכם איפה המידע. זה מגן מפני טעות הקלדה ב-`ES_DATA_DIR`.

## שדרוג לגרסה חדשה בהמשך

**מ-9.3.3 ל-9.5.7** יש runbook מלא, לכל מספר של nodes ושל שרתי Kibana, עם סקריפטים משלו ([עם סקריפטים](../upgrade-9.3.3-to-9.5.7/01-upgrade-with-scripts.md)) או ידנית ([ידני](../upgrade-9.3.3-to-9.5.7/02-upgrade-manual.md)). הדרך הקצרה שלמטה, עם `upgrade.sh`, עדיין עובדת ל-cluster שה-runbook הזה בנה.

1. **קוראים את ה-release notes** של הגרסה החדשה: ‏breaking changes, וכל מה שצריך לעשות אחרי השדרוג. בתוך 9.x, ‏Elasticsearch משתדרג node אחד בכל פעם. לגרסה ראשית חדשה יש כללים משלה: קוראים קודם את מדריך השדרוג של Elastic בשבילה. אי אפשר להוריד גרסה של Elasticsearch.
2. **מורידים** את החבילות החדשות עם ה-PowerShell של 1.1, עם הגרסה החדשה ב-`$v`.
3. **מעלים** את החבילה החדשה של כל שרת (+ `.sha512`) לתיקיית הבית שלו ב-MobaXterm, כמו ב-2.2. אחר כך, **ALL 5** ‏(MultiExec, כ-root), עם הגרסה החדשה שלכם:
   ```bash
   bash /opt/elk-airgap/setup-bundle.sh
   sed -i 's/^ELASTIC_VERSION=.*/ELASTIC_VERSION=9.5.7/' /opt/elk-airgap/scripts/env.sh
   ```
4. **מצלמים snapshot** אם הגדרתם `ES_SNAPSHOT_DIR`. ב-es-node1, רושמים את ה-repository בפעם הראשונה, ואז מצלמים snapshot:
   ```bash
   CA=/etc/elasticsearch/certs/http_ca.crt
   curl -s --cacert $CA -u elastic -X PUT https://localhost:9200/_snapshot/backup -H 'Content-Type: application/json' \
     -d '{"type":"fs","settings":{"location":"<ES_SNAPSHOT_DIR>"}}'           # first time only
   curl -s --cacert $CA -u elastic -X PUT "https://localhost:9200/_snapshot/backup/before-$(date +%Y%m%d)?wait_for_completion=true"
   ```
5. **Elasticsearch, ‏node אחד בכל פעם** ‏(MultiExec כבוי). בלשונית של כל node, קודם הרצת הניסיון, שלא משנה כלום ואומרת אם ה-node הזה יכול ללכת עכשיו (ה-master הנבחר הולך אחרון), ואז השדרוג:
   ```bash
   cd /opt/elk-airgap/scripts
   ./upgrade.sh --dry-run
   ./upgrade.sh
   ```
   עד שה-node האחרון מסתיים, ה-cluster יכול להישאר צהוב. זה תקין והסקריפט מקבל את זה. אם הסקריפט נעצר באמצע, מתקנים את הסיבה ומריצים אותו שוב: הוא מסיים את העבודה.
6. **kibana1:** ‏`./upgrade.sh`. הוא מסרב עד שכל 3 ה-nodes רצים על הגרסה החדשה.
7. **logstash1:** ‏`./upgrade.sh`.
8. **ALL 5:** ‏`./check.sh`.
9. **רק 9.5 ומעלה:** ‏Elasticsearch 9.5 מוסיף הצפנה של ה-cluster state. ‏cluster משודרג נשאר תקין בלעדיה, אבל מדווח שהיא לא מוגדרת. אחרי ה-node האחרון, ב-**כל** node (הדף של Elastic על [הצפנת ה-cluster state](https://www.elastic.co/docs/reference/elasticsearch/cluster-state-encryption-key)):
   ```bash
   /usr/share/elasticsearch/bin/elasticsearch-keystore add cluster.state.encryption.password.v1
   /usr/share/elasticsearch/bin/elasticsearch-keystore add cluster.state.encryption.active_password_id   # type: v1
   ```
   ואז פעם אחת, ב-es-node1:
   ```bash
   curl -s --cacert /etc/elasticsearch/certs/http_ca.crt -u elastic -X POST https://localhost:9200/_nodes/reload_secure_settings
   ```

## פתרון תקלות

ה-logs:

```bash
tail -n 100 /var/log/elasticsearch/<CLUSTER_NAME>.log
journalctl -u elasticsearch -n 50          # or kibana, logstash
tail -n 50 /var/log/kibana/kibana.log
tail -n 50 /var/log/logstash/logstash-plain.log
ls /var/log/elk-airgap/                    # install output and the Logstash config test
```

| מה רואים | למה | מה עושים |
| --- | --- | --- |
| `$'\r': command not found` | סופי שורה של Windows | ‏`sudo bash ~/elk-airgap/setup-bundle.sh.txt` שוב: הוא מסיר אותם |
| `None of this VM's IPs is in env.sh` | IP שגוי ב-`env.sh` | מתקנים את `/opt/elk-airgap/scripts/env.sh` בכל 5 השרתים |
| `GPG-KEY-elasticsearch is not in ... (optional)` ‏(WARN) | לא העליתם את המפתח של Elastic | כלום, או מורידים אותו (1.1) גם לבדיקת החתימה. בדיקת ה-SHA-512 מגינה על החבילה |
| `rpm refused Elastic's signing key` ‏(WARN) | ‏RHEL 9 ומעלה דוחים מפתחות שחתומים ב-SHA-1, והמפתח של Elastic הוא כזה | כלום: בדיקת ה-SHA-512 מגינה על החבילה |
| `SHA-512 does NOT match` | החבילה הגיעה פגומה | מעלים אותה שוב |
| ‏Node 1 לא עולה; ה-log מזכיר bootstrap checks | הגדרת מערכת נמוכה מדי | ‏`./prepare-os.sh`; ה-log מציין את ההגדרה |
| הצטרפות: ‏`No address in the token is reachable` | ‏Node 2 לא מגיע ל-node 1 ב-9200 | ‏`./check-network.sh` ב-node 2; ‏`./prepare-os.sh` ב-node 1 |
| הצטרפות: ה-token פג או לא תקין | ‏Tokens תקפים ל-30 דקות, ‏node אחד לכל אחד | ‏`./node-token.sh` ב-node 1 בשביל חדש, ואז ההתקנה שוב |
| הצטרפות: ‏`this node has started before, so it cannot be enrolled` | ה-node הופעל בלי token | "התחלה מחדש על שרת אחד" למטה, ואז 3.5 |
| ‏node למעלה אבל לא ב-cluster | פורט 9300 חסום | ‏`./check-network.sh` בשני ה-nodes |
| ‏Kibana או Logstash: ‏`Could not get the CA from the cluster` | אין טרמינל לשאול בו, או שאף node לא ענה ב-9200 | מעתיקים את ה-CA ידנית: בלשונית של es-node1, ‏`cat /opt/elk-airgap/certs/http_ca.crt` ומעתיקים את כל השורות. בלשונית של kibana1 או logstash1, ‏`mkdir -p /opt/elk-airgap/certs && vi /opt/elk-airgap/certs/http_ca.crt`, מדביקים, שומרים. מריצים שוב את ההתקנה |
| `TLS to <ip>:9200: ... IP address mismatch` | ה-IP של ה-node השתנה אחרי ההתקנה שלו | מחזירים לשרת את ה-IP הישן שלו, או מתחילים מחדש על ה-node הזה |
| `cluster.initial_master_nodes is still set` | ‏3.7 לא בוצע | ‏`./finish-cluster.sh` ב-es-node1 |
| תקינות צהובה | אי אפשר להקצות replica, לעיתים קרובות כי דיסק מעל 85% | שורות הדיסק של `./check.sh`; ‏`GET _cluster/allocation/explain` ב-Kibana Dev Tools |
| ‏Kibana: ‏"Kibana server is not ready yet" במשך דקות | ‏Kibana לא יכול להשתמש ב-Elasticsearch | ‏`./check.sh` ב-kibana1; ‏`tail /var/log/kibana/kibana.log` |
| ‏Logstash: בדיקת ההגדרות נכשלה | שגיאה בקובץ של `conf.d` | קובץ ה-log שהוא מציין ב-`/var/log/elk-airgap/` מראה את השורה |
| ה-log של Logstash: ‏401 מ-Elasticsearch | הסיסמה השמורה של Logstash כבר לא מתאימה | ‏`./install-logstash.sh --rotate-password` |
| ה-log של Logstash: ‏403 | ה-pipeline כותב ל-index מחוץ ל-`logs-*`, ‏`logstash-*`, ‏`ecs-logstash-*` | משתמשים בשם תחתם |
| השדרוג נעצר באמצע | ה-node לא חזר בזמן | מתקנים, ואז `./upgrade.sh` שוב על אותו node |
| הסיסמה של elastic אבדה | — | בכל node: ‏`/usr/share/elasticsearch/bin/elasticsearch-reset-password -u elastic -i` |
| ‏`use-own-cert.sh`: ‏`This is es-node2's certificate, not es-node1's` | ה-PFX של node אחר | מעלים את ה-PFX של ה-node הנכון |
| ‏`use-own-cert.sh`: ‏`Not accepted against your CA` | ‏`trust` קיבל CA אחר מזה שהנפיק את ה-certificate, או שחסר לו ה-intermediate | ‏`./use-own-cert.sh check` מראה את המנפיק; מריצים שוב את `trust` עם ה-root וה-intermediate CA |
| ‏`use-own-cert.sh`: ‏`keystore password was incorrect` | סיסמת PFX שגויה | מריצים שוב ומקלידים את הנכונה |

## התחלה מחדש על שרת אחד

לשרת שמשהו השתבש בו במהלך ההתקנה, לפני שהוא מחזיק מידע שאתם צריכים. **זה מוחק את מה ש-Elasticsearch, ‏Kibana או Logstash שמרו בשרת הזה, ואי אפשר לבטל את זה.** מריצים רק את הבלוק של ה-role של השרת הזה, כ-root.

```bash
# Elasticsearch node
systemctl stop elasticsearch; rpm -e elasticsearch
rm -rf /etc/elasticsearch /etc/sysconfig/elasticsearch.rpmsave /var/log/elasticsearch /var/lib/elasticsearch-tmp
find /var/lib/elasticsearch -mindepth 1 -delete      # the data: use your ES_DATA_DIR if you set one

# Kibana
systemctl stop kibana; rpm -e kibana; rm -rf /etc/kibana /var/lib/kibana /var/log/kibana

# Logstash
systemctl stop logstash; rpm -e logstash; rm -rf /etc/logstash /var/lib/logstash /var/log/logstash /etc/sysconfig/logstash
```

אחר כך מריצים שוב את שלב ההתקנה של השרת הזה. התחלה מחדש על es-node1 פירושה cluster חדש, ולכן מתחילים מחדש על כל 3 ה-nodes.

## נספח A — מה הסקריפטים עושים

| סקריפט | איפה | מה הוא עושה |
| --- | --- | --- |
| `setup-bundle.sh` | כל שרת | שמות קבצים אמיתיים, סופי שורה של Linux, חבילות לתוך `packages/`, הכול ל-`/opt/elk-airgap` |
| `preflight.sh` | כל שרת | קריאה בלבד: מערכת ההפעלה, CPU, ‏RAM, דיסק, swap, סנכרון זמן, ‏`/tmp`, פורטים פנויים, ה-checksums של החבילות |
| `prepare-os.sh` | כל שרת | ‏firewalld: ‏9200 פתוח ו-9300 רק בין 3 ה-nodes, ‏5601 ב-Kibana, ‏5044 ב-Logstash. ב-nodes: כיבוי swap (גם ב-`/etc/fstab`), ‏`vm.max_map_count=1048576`, ‏`vm.swappiness=1` |
| `check-network.sh` | כל שרת | בודק כל פורט שהשרת הזה צריך. ‏`--all` בודק כל פורט של כל שרת; ‏`HOST:PORT` בודק אחד |
| `install-elasticsearch.sh` | כל node | בודק את החבילה (SHA-512, המפתח של Elastic, חתימה), מתקין אותה, מצרף את nodes 2 ו-3 עם ה-token, כותב את ההגדרות, מפעיל את ה-node, ובודק אותו. מריצים שוב אחרי שינוי ב-`env.sh`: הוא מחיל אותו, ומעביר את המידע כש-`ES_DATA_DIR` השתנה |
| `node-token.sh` | es-node1 | מדפיס enrollment token ל-node |
| `finish-cluster.sh` | es-node1 | מסיר את `cluster.initial_master_nodes` אחרי שכל ה-nodes הצטרפו (לא צריך הפעלה מחדש), ואז בודק את ה-cluster |
| `install-kibana.sh` | kibana1 | משיג את ה-CA, יוצר service token ל-Kibana ואת 3 מפתחות ההצפנה שלו ב-keystore של Kibana, מחבר את Kibana ל-**כל 3 ה-nodes**, הגדרות air gap, ‏`monitoring.ui.ccs.enabled: false`, הפעלה, בדיקה |
| `install-logstash.sh` | logstash1 | משיג את ה-CA, יוצר role ‏`logstash_writer` ומשתמש `logstash_internal` (סיסמה אקראית, שמורה רק ב-keystore של Logstash), תור על הדיסק, ‏pipeline ‏`/etc/logstash/conf.d/main.conf`, בדיקת הגדרות, הפעלה, אירוע בדיקה |
| `check.sh` | כל שרת | שירות, פורטים, תקינות, nodes, ‏roles, ‏master, דיסקים, ‏TLS לכל node, תפוגת certificates. ‏`./check.sh cluster` בודק רק את ה-cluster |
| `upgrade.sh` | כל שרת בתורו | ‏Rolling upgrade לגרסה שב-`env.sh` |
| `use-own-cert.sh` | כל שרת (חלק 5) | certificates משלכם ל-9200: ‏`check` ל-PFX, ‏`trust` ל-CA שלכם, ‏`install` ל-PFX של node, ‏`undo` |
| `remote.sh` | שרת קפיצה (jump host) של Linux | הדרך השנייה לעבוד: ראו נספח B |

**אבטחה.** זו ההגדרה האוטומטית של ה-RPM עצמו, כמו במדריך של Elastic. ‏Node 1 יוצר CA, כל node מקבל ממנו certificates, ‏9200 הוא HTTPS, וה-nodes משתמשים ב-TLS ביניהם. ‏Kibana ו-Logstash בודקים את ה-certificates במלואם, כולל ה-IP של כל node. דפדפנים מגיעים ל-Kibana ב-`http://` על 5601. חלק 5 מעביר את 9200 ל-certificates של הארגון שלכם. הסיסמה היחידה שלכם היא של `elastic`. ה-token של Kibana והסיסמה של Logstash נמצאים ב-keystores שלהם.

**קבצי הגדרות.** הסקריפטים כותבים את ההגדרות שלהם בסוף `elasticsearch.yml`, ‏`kibana.yml` ו-`logstash.yml`, בין שתי שורות שמתחילות ב-`# ----- BEGIN elk-airgap` ו-`# ----- END elk-airgap`. שורה עם אותה הגדרה במקום אחר בקובץ הופכת להערה עם `#elk-airgap# `. הקובץ מגובה לפני כל שינוי. כדי לשנות ערך, משנים את `env.sh` ומריצים שוב את הסקריפט. ב-es-node1 הבלוק נראה כך:

```yaml
cluster.name: es-prod
node.name: es-node1
path.data: /var/lib/elasticsearch
transport.host: 10.0.0.11              # one fixed IP: the nodes find each other on it
http.host: 0.0.0.0                     # clients may use any interface, including localhost
http.publish_host: 10.0.0.11
discovery.seed_hosts: ["10.0.0.11:9300", "10.0.0.12:9300", "10.0.0.13:9300"]
cluster.initial_master_nodes: ["es-node1"]   # first start only; finish-cluster.sh removes it
ingest.geoip.downloader.enabled: false # air gap: no GeoIP downloads
```

**בהשוואה ל-cluster שהוגדר ידנית.** הגדרות שאולי תראו במקומות אחרים, ומה שהסקריפטים עושים במקומן:

| ידנית, לעיתים קרובות | כאן | למה |
| --- | --- | --- |
| `network.host: 0.0.0.0` | ‏`transport.host: <node IP>`, ‏`http.host: 0.0.0.0`, ‏`http.publish_host: <node IP>` | אותו דבר ללקוחות: ה-HTTP מאזין בכל מקום. ה-transport קשור ל-IP אחד, כך שבשרת עם כמה כרטיסי רשת כל node מכריז על הכתובת הנכונה. ‏`http.publish_host` עושה את אותו הדבר ללקוחות שמגלים את ה-nodes. |
| ‏`discovery.seed_hosts` עם שמות שרתים | אותו דבר, עם כתובות IP | שניהם עובדים. כתובות IP לא תלויות ב-DNS, ובסביבות air gap לעיתים קרובות אין DNS. |
| מפתחות ההצפנה של Kibana ב-`kibana.yml` | ב-keystore של Kibana ‏(`kibana-keystore list` מראה אותם) | אותה השפעה, והמפתחות לא נמצאים בקובץ טקסט רגיל. |
| בלי `server.publicBaseUrl` | `server.publicBaseUrl` | ‏Kibana מזהיר בלעדיו, ומשתמש בו לקישורים בהתראות ובדוחות. |
| בלי `xpack.fleet.isAirGapped` | `xpack.fleet.isAirGapped: true` | ‏Fleet מפסיק אז לנסות להגיע ל-package registry של Elastic באינטרנט. |
| ‏`server.port` לא מופיע | `server.port: 5601` | ברירת המחדל, כתובה במפורש. |

**שתי בחירות ששונות מהמדריך של Elastic.** ה-transport קשור ל-IP של ה-node, לא ל-`0.0.0.0`: בשרת עם שני כרטיסי רשת, ה-node מכריז אז לאחרים על הכתובת הנכונה. ‏Kibana מחובר בלי ה-enrollment בדפדפן, כי ה-enrollment בדפדפן מפרט רק node אחד ו-Kibana היה מאבד את Elasticsearch בכל פעם שה-node הזה למטה. הסקריפט מפרט את כל 3.

**דרכי רשת** (`check-network.sh` בודק אותן):

| מ- | ל- | פורט |
| --- | --- | --- |
| כל node של Elasticsearch | שני האחרים | 9300 |
| es-node2, es-node3 | es-node1 | 9200 (הצטרפות) |
| Kibana, Logstash | כל 3 ה-nodes | 9200 |
| הדפדפנים של המשתמשים | Kibana | 5601 |
| שולחי Beats | Logstash | 5044 |
| מנהלים ואפליקציות | כל 3 ה-nodes | 9200 |

**גדלים מומלצים:** ‏Elasticsearch ‏4 CPU, ‏16 GB RAM ודיסק מידע; ‏Kibana ו-Logstash ‏2 CPU ו-4 GB כל אחד. ‏`preflight.sh` מזהיר מתחת למינימום שב-`env.sh`.

## נספח B — דרכים אחרות לעבוד

- **שרת קפיצה של Linux במקום MobaXterm.** אם שרת Linux אחד מגיע ל-5 השרתים ב-SSH עם sudo, שמים שם את התיקייה. ‏`scripts/remote.sh copy` מעתיק אותה לכל 5. ‏`scripts/remote.sh run preflight.sh` ‏(או כל סקריפט) מריץ סקריפט על כל 5, אחד אחרי השני. ‏`scripts/remote.sh ca` מעתיק את ה-CA. שלבי ההתקנה שואלים שאלות, ולכן מריצים אותם בחיבור של כל שרת עצמו.
- **הורדה ב-Linux במקום Windows:**
  ```bash
  v=9.3.3
  for p in elasticsearch kibana logstash; do
    curl -fLO https://artifacts.elastic.co/downloads/$p/$p-$v-x86_64.rpm
    curl -fLO https://artifacts.elastic.co/downloads/$p/$p-$v-x86_64.rpm.sha512
  done
  curl -fLO https://artifacts.elastic.co/GPG-KEY-elasticsearch
  sha512sum -c *.sha512
  ```
- **בלי קבצי .txt.** אם מנגנון ההעברה מקבל קבצי `.sh`, מעלים את `rhel-vms/elk-airgap/` מ-GitHub כמו שהוא, ומריצים `sudo bash ~/elk-airgap/setup-bundle.sh`.

## נספח C — יצירת חבילת ה-txt. מ-GitHub

כשהסקריפטים משתנים ב-git: ב-GitHub, ‏**Code → Download ZIP**, מחלצים ל-Downloads, ואז ב-PowerShell:

```powershell
$src = "$HOME\Downloads\elasticsearch-main\rhel-vms\elk-airgap"
$out = "C:\elastic-transfer\elk-airgap"
Remove-Item $out -Recurse -Force -ErrorAction SilentlyContinue
Copy-Item $src $out -Recurse
Get-ChildItem $out -Recurse -Force -File -Filter '.*' | Remove-Item                 # .gitignore and similar
Get-ChildItem $out -Recurse -File -Include *.sh, *.md, *.conf | Rename-Item -NewName { $_.Name + ".txt" }
Copy-Item "$out\scripts\env.example.sh.txt" "$out\scripts\env.sh.txt"
Compress-Archive $out "C:\elastic-transfer\elk-airgap-bundle-txt.zip" -Force
```

## מקורות

- [Elastic: מדריך, התקנה self-managed על כמה שרתים](https://www.elastic.co/docs/deploy-manage/deploy/self-managed/tutorial-self-managed-install)
- [Elastic: התקנת Elasticsearch עם RPM](https://www.elastic.co/docs/deploy-manage/deploy/self-managed/install-elasticsearch-with-rpm): הגדרת אבטחה אוטומטית, ‏enrollment, ה-fingerprint של מפתח החתימה
- [Elastic: ‏elasticsearch-reconfigure-node](https://www.elastic.co/docs/reference/elasticsearch/command-line-tools/reconfigure-node)
- [Elastic: התקנת Kibana עם RPM](https://www.elastic.co/docs/deploy-manage/deploy/self-managed/install-kibana-with-rpm) ו-[הגדרות Kibana](https://www.elastic.co/docs/reference/kibana/configuration-reference/general-settings)
- [Elastic: ‏Secure settings ‏(keystores)](https://www.elastic.co/docs/deploy-manage/security/secure-settings)
- [Elastic: אבטחת החיבור של Logstash ל-Elasticsearch](https://www.elastic.co/docs/reference/logstash/secure-connection) ו-[ה-keystore של Logstash](https://www.elastic.co/docs/reference/logstash/keystore)
- [Elastic: ‏vm.max_map_count](https://www.elastic.co/docs/deploy-manage/deploy/self-managed/vm-max-map-count) ו-[כיבוי swapping](https://www.elastic.co/docs/deploy-manage/deploy/self-managed/setup-configuration-memory)
- [Elastic: שדרוג Elasticsearch ‏(rolling upgrade)](https://www.elastic.co/docs/deploy-manage/upgrade/deployment-or-cluster/elasticsearch)
- [Elastic: הצפנת ה-cluster state ‏(9.5+)](https://www.elastic.co/docs/reference/elasticsearch/cluster-state-encryption-key)
- [Red Hat: חתימות חבילות ב-SHA-1 לא אמינות יותר ב-RHEL 9](https://www.redhat.com/en/blog/rhel-security-sha-1-package-signatures-distrusted-rhel-9)
