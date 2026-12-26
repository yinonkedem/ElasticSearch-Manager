---
title: הדיסק מלא: indices חסומים לכתיבה
summary: אחרי ספי הדיסק node לא מקבל shards חדשים, אחר כך מעביר shards ממנו, וב-95% כל index עליו נהיה לקריאה בלבד.
category: resources
order: 10
---
## איך רואים את זה

- כתיבות נכשלות עם `FORBIDDEN/12/index read-only / allow delete (api)` או `TOO_MANY_REQUESTS/12/disk usage exceeded flood-stage watermark`.
- Shards נשארים לא מוקצים עם "the node is above the low watermark".

הספים, כברירת מחדל: **85%** ‏(low: אין shards חדשים על ה-node), **90%** ‏(high: shards עוברים ממנו), **95%** ‏(flood stage: כל index שיש לו shard על ה-node נחסם לכתיבה).

## לראות את הדיסק של כל node

```
GET _cat/allocation?v&s=disk.percent:desc
GET _cat/indices?v&h=index,pri,rep,store.size&s=store.size:desc
```

בשרת, כדי לראות מה תופס את המקום:

```bash
df -h /var/lib/elasticsearch
du -sh /var/lib/elasticsearch /var/log/elasticsearch
find /var/lib/elasticsearch -name '*.hprof' -size +100M
```

## לתקן

1. **קודם מפנים מקום בדיסק.** מוחקים indices שכבר לא צריך (`DELETE old-logs-2025.*`, אחרי snapshot אם יש ספק), מסירים heap dumps ישנים ו-logs דחוסים בשרת, או מגדירים פחות replicas ל-indices ישנים. הוספת דיסק או nodes היא התיקון לטווח ארוך.
2. **מסירים את חסימת הכתיבה.** מגרסה 7.4 Elasticsearch מסיר אותה לבד כשה-node חוזר אל מתחת לסף ה-high. כדי להסיר אותה מיד (היא חוזרת אם הדיסק עדיין מלא כל כך):

   ```
   PUT */_settings?expand_wildcards=all
   { "index.blocks.read_only_allow_delete": null }
   ```

   הדף מוצא את ה-indices החסומים בכל cluster, ו-**ביצוע** מסיר את החסימה בדיוק מהם.

> [!NOTE]
> ‏`index.blocks.write` היא חסימה אחרת: מישהו הגדיר אותה בכוונה (למשל לפני force merge). התיקון שלמעלה לא נוגע בה.

## לקנות זמן

העלאת הספים רק דוחה את הבעיה. אם חייבים, מעלים אותם מעט, ומחזירים כשיש מקום:

```
PUT _cluster/settings
{
  "persistent": {
    "cluster.routing.allocation.disk.watermark.low": "90%",
    "cluster.routing.allocation.disk.watermark.high": "95%",
    "cluster.routing.allocation.disk.watermark.flood_stage": "97%"
  }
}
```

```
PUT _cluster/settings
{
  "persistent": {
    "cluster.routing.allocation.disk.watermark.low": null,
    "cluster.routing.allocation.disk.watermark.high": null,
    "cluster.routing.allocation.disk.watermark.flood_stage": null
  }
}
```

## כדי שזה לא יחזור

Lifecycle policy שמוחקת מידע ישן, ו-**דוחות → קיבולת**, שמראה מה גדל ומתי הדיסק יתמלא.
