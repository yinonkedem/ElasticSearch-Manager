---
topic: חיפוש סמנטי
---

# Runbook: חיפוש סמנטי עם E5 על שרתי ה-RHEL ‏(air-gapped)

נכתב ב-2026-12-14. לגרסה 9.3.3 ול-cluster מ-[01-deploy.md](01-deploy.md). הגרסה ל-Kubernetes היא [02-semantic-search-e5-nomic.md](../../kubernetes/eck-airgap-tanzu-simple/02-semantic-search-e5-nomic.md).

## איך זה עובד (קוראים פעם אחת)

- ‏E5 ‏(`multilingual-e5-small`) הופך טקסט לווקטורים, כך שחיפוש מוצא מסמכים לפי משמעות, בהרבה שפות. הוא רץ בתוך Elasticsearch, על ה-CPUs של ה-nodes. אין שום דבר אחר להתקין.
- בדרך כלל Elasticsearch מוריד את E5 מהאינטרנט. כאן מעתיקים את 3 הקבצים שלו ל-`/etc/elasticsearch/models` בשלושת ה-nodes של Elasticsearch, והגדרת cluster אחת אומרת ל-Elasticsearch לקרוא אותם משם. התיקייה צריכה להיות בתוך תיקיית ה-config של Elasticsearch, שבשרתים האלה היא `/etc/elasticsearch`. לא צריך שרת HTTP ולא צריך הפעלה מחדש.
- ‏Elasticsearch מעתיק את המודל לתוך ה-cluster פעם אחת (חלק 4). אחרי זה החיפוש לא משתמש בקבצים שעל הדיסק. שומרים אותם להתקנה מחדש.
- **רישיון:** ‏E5 דורש רישיון Platinum או Enterprise, או את ה-trial של 30 יום. בודקים ב-Kibana: ‏**Stack Management → License Management**. ב-Basic, חלק 4 נכשל עם שגיאת רישיון.
- חלקים 3 עד 5 רצים ב-**Kibana → Dev Tools**, מחוברים כ-`elastic`. מריצים כל בקשה לבד: שמים בה את הסמן ולוחצים ▶.

| איפה | מה שם |
| --- | --- |
| es-node1, es-node2, es-node3 | שלושת קבצי E5, ב-`/etc/elasticsearch/models` |
| Kibana → Dev Tools | הגדרת cluster אחת, המודל, ה-endpoint ‏`e5`, ה-indexes שלכם |
| kibana1, logstash1 | כלום |

## חלק 1 — הורדת 3 הקבצים (ב-Windows, בצד של האינטרנט)

ב-PowerShell. מקלידים `curl.exe`, לא `curl`: ב-Windows PowerShell, ‏`curl` היא פקודה אחרת.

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

שומרים את 3 ערכי ה-hash ב-Notepad: שלב 2.2 משווה אליהם. מעבירים את 3 הקבצים לתוך ה-air gap. אם מנגנון ההעברה מקבל רק קבצי `.txt`, מוסיפים `.txt` לשמות: שלב 2.2 מוריד אותו.

משאירים את השמות בדיוק כפי שהורדו. אם כבר יש לכם את הגרסה הכללית (שמות בלי `_linux-x86_64`), גם היא עובדת: משתמשים ב-model ID ‏`.multilingual-e5-small` בחלק 4.

ב-Linux במקום Windows:

```bash
m=multilingual-e5-small_linux-x86_64
for ext in metadata.json pt vocab.json; do curl -fLO https://ml-models.elastic.co/$m.$ext; done
sha256sum $m.*
```

## חלק 2 — שמים את הקבצים בשלושת ה-nodes של Elasticsearch ‏(MobaXterm)

### 2.1 העלאה

גוררים את 3 הקבצים לתיקיית הבית של **es-node1, es-node2 ו-es-node3** (חלונית ה-Sftp משמאל). ‏kibana1 ו-logstash1 לא צריכים אותם.

### 2.2 ‏es-node1, es-node2, es-node3 — מעבירים אותם למקום

כאן MultiExec צריך להגיע רק לשלוש הלשוניות של Elasticsearch: סוגרים קודם את הלשוניות של kibana1 ו-logstash1, או מקלידים את הפקודות בכל אחת משלוש הלשוניות. קודם הופכים ל-root אם עדיין לא (`sudo -i`), ואז:

```bash
H=$(getent passwd "${SUDO_USER:-root}" | cut -d: -f6)          # the home folder you uploaded to
for f in "$H"/multilingual-e5-small*.txt; do [ -f "$f" ] && mv "$f" "${f%.txt}"; done   # takes off a .txt
sha256sum "$H"/multilingual-e5-small*
```

כל ערך צריך להתאים לערך מחלק 1. ערך שונה אומר שהקובץ השתנה בדרך: מעלים אותו שוב. קובץ ה-`.pt` בינארי, והעברה שמתייחסת אליו כטקסט שוברת אותו.

```bash
mkdir -p /etc/elasticsearch/models
mv "$H"/multilingual-e5-small* /etc/elasticsearch/models/
chown -R root:elasticsearch /etc/elasticsearch/models
chmod 750 /etc/elasticsearch/models && chmod 640 /etc/elasticsearch/models/*
restorecon -R /etc/elasticsearch/models          # SELinux labels: the files came from a home folder
ls -l /etc/elasticsearch/models
```

צריכים להופיע 3 הקבצים, בבעלות `root elasticsearch`, עם `-rw-r-----`.

## חלק 3 — מפנים את Elasticsearch לתיקייה (Kibana → Dev Tools)

```
PUT _cluster/settings
{
  "persistent": {
    "xpack.ml.model_repository": "file:///etc/elasticsearch/models/"
  }
}
```

צריך להופיע `"acknowledged" : true`. ההגדרה חלה על כל ה-nodes בבת אחת ונשארת אחרי הפעלות מחדש.

הדף של Elastic על E5 שם את אותה הגדרה ב-`elasticsearch.yml` במקום זה, ואז צריך rolling restart. אם כבר עשיתם את זה, עם `file:///etc/elasticsearch/models/`, מדלגים על החלק הזה: שתי הדרכים עובדות.

## חלק 4 — טוענים את המודל ויוצרים את ה-endpoint ‏`e5` ‏(Dev Tools)

עושים את זה לפי הסדר: קודם מעתיקים את המודל לתוך ה-cluster ומחכים שההעתקה תסתיים, ואז יוצרים את ה-endpoint, שמפעיל את המודל. מודל שהופעל לפני שההעתקה שלו הסתיימה נכשל עם "Model definition truncated".

עם הקבצים הכלליים, משתמשים בכל מקום למטה ב-`.multilingual-e5-small` במקום ב-`.multilingual-e5-small_linux-x86_64`.

### 4.1 מעתיקים את המודל לתוך ה-cluster

```
PUT _ml/trained_models/.multilingual-e5-small_linux-x86_64
{
  "input": { "field_names": ["text_field"] }
}
```

הוא עונה מיד. ההעתקה ממשיכה ברקע.

### 4.2 מחכים שההעתקה תסתיים

```
GET _ml/trained_models/.multilingual-e5-small_linux-x86_64?include=definition_status&filter_path=trained_model_configs.fully_defined
```

מריצים שוב כל כמה שניות עד שכתוב `"fully_defined" : true`. רק אז ממשיכים.

### 4.3 יוצרים את ה-endpoint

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

הוא מפעיל את המודל על אחד ה-nodes ועונה עם ההגדרות של ה-endpoint. חלק 5 משתמש ב-endpoint לפי השם שלו, `e5`.

### 4.4 בדיקה

```
GET _ml/trained_models/.multilingual-e5-small_linux-x86_64/_stats?filter_path=trained_model_stats.deployment_stats.state

POST _inference/text_embedding/e5
{
  "input": "hello world"
}
```

הראשונה צריכה להחזיר `"state" : "started"`. השנייה מחזירה רשימה של 384 מספרים. המודל מופיע גם ב-Kibana תחת **Machine Learning → Trained Models**.

המודל רץ על node אחד. כשה-node הזה נעצר, למשל בהפעלה מחדש או בשדרוג, Elasticsearch מפעיל את המודל על node אחר. במשך הדקה הזו, כתיבה לשדות E5 וחיפושים סמנטיים יכולים להיכשל: מנסים שוב כש-4.4 אומר `started`.

## חלק 5 — משתמשים בזה לחיפוש סמנטי (Dev Tools)

שדה `semantic_text` עושה את כל העבודה: Elasticsearch הופך כל מסמך לווקטורים עם `e5` כשכותבים אותו, והופך את השאילתה לווקטור כשמחפשים. לא צריך ingest pipeline.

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

החיפוש מוצא את המסמך למרות שהשאילתה משתמשת במילים אחרות. ‏E5 רב-לשוני, ולכן שאלה בעברית מוצאת גם טקסט באנגלית.

למידע שלכם, נותנים לכל שדה שרוצים לחפש בו לפי משמעות `"type": "semantic_text", "inference_id": "e5"`. לווקטורים ב-index כזה יש משמעות רק עם E5: כדי להעביר index למודל אחר, עושים לו re-index לתוך index חדש.

**בהמשך:**

- **שדרוגים:** המודל השמור וה-endpoint ‏`e5` נשארים ב-cluster. אחרי ה-node האחרון של שדרוג (01-deploy.md, "שדרוג לגרסה חדשה בהמשך"), מריצים את הבדיקות של 4.4.
- **הסרת E5:** שתי בקשות ה-`DELETE` שלמטה, ואחר כך ה-indexes שמשתמשים בו.

## פתרון תקלות

ה-logs הם אותם logs כמו ב-[01-deploy.md](01-deploy.md#פתרון-תקלות). שגיאות של המודל נמצאות ב-log של ה-master הנבחר: ‏`./check.sh cluster` מראה איזה node זה.

| מה רואים | למה | מה עושים |
| --- | --- | --- |
| חלק 3 נדחה, והשגיאה מזכירה את תיקיית ה-config | התיקייה לא נמצאת בתוך `/etc/elasticsearch` | משתמשים בדיוק ב-`file:///etc/elasticsearch/models/` |
| ‏4.1: שגיאה על הרישיון | רישיון Basic | **Stack Management → License Management**: מעלים קובץ רישיון Platinum או Enterprise, או מתחילים את ה-trial |
| ‏4.1: ‏"not found", או שגיאה בקריאת קובץ | לאחד ה-nodes חסרים הקבצים, שם שגוי (נשאר `.txt`, או ש-Windows הוסיף ` (1)`), או שההגדרה חסרה | ‏`ls -l /etc/elasticsearch/models` בשלושת ה-nodes. ב-Dev Tools: ‏`GET _cluster/settings?filter_path=**.model_repository` |
| ‏4.1: access denied | Elasticsearch לא יכול לקרוא את הקבצים | שורות ה-`chown` וה-`chmod` של 2.2 שוב, בשלושת ה-nodes |
| ‏4.2 נשאר `false` במשך דקות | ההעתקה נעצרה | ה-log של ה-master הנבחר: ‏`grep -i model /var/log/elasticsearch/<CLUSTER_NAME>.log \| tail -n 20` |
| ‏4.3: ה-endpoint כבר קיים | ניסיון קודם יצר אותו | ‏`DELETE _inference/text_embedding/e5`, ואז 4.3 שוב |
| המצב נשאר `starting`, או שגיאה על זיכרון | ל-nodes יש מעט מדי זיכרון ל-machine learning | נותנים ל-VMs יותר RAM ‏(01-deploy.md מציע 16 GB). ‏`GET _ml/memory/_stats?human` מראה מה יש לכל node |
| שגיאה שמזכירה את הפלטפורמה או את ה-CPU | הגרסה המותאמת לא רצה על ה-CPUs האלה | משתמשים בקבצים הכלליים (`multilingual-e5-small.*`) וב-model ID ‏`.multilingual-e5-small` |
| ‏"Model definition truncated" | המודל הופעל לפני שההעתקה שלו הסתיימה, או שקובץ הגיע פגום | מוחקים את שניהם (למטה), משווים את ה-hashes ‏(2.2), ואז 4.1, מחכים ל-`true` ב-4.2, ואז 4.3 |
| חיפוש אומר שה-inference endpoint לא נמצא | ל-endpoint יש שם אחר | ‏`GET _inference/_all` |

מוחקים ניסיון שנכשל לפני שמנסים שוב (תשובת "not found" תקינה):

```
DELETE _inference/text_embedding/e5?force=true

DELETE _ml/trained_models/.multilingual-e5-small_linux-x86_64?force=true
```

## מקורות

- [Elastic: E5, כולל ההתקנה ב-air gap ושמות הקבצים](https://www.elastic.co/docs/explore-analyze/machine-learning/nlp/ml-nlp-e5)
- [Elastic: הגדרות machine learning ‏(`xpack.ml.model_repository`)](https://www.elastic.co/docs/reference/elasticsearch/configuration-reference/machine-learning-settings)
- [Elastic: יצירת inference endpoint של Elasticsearch](https://www.elastic.co/docs/api/doc/elasticsearch/operation/operation-inference-put-elasticsearch)
- [Elastic: סוג השדה `semantic_text`](https://www.elastic.co/docs/reference/elasticsearch/mapping-reference/semantic-text)
