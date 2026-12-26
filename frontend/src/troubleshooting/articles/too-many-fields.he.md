---
title: יותר מדי שדות
summary: Index דוחה מסמכים עם שדות חדשים כשיש לו index.mapping.total_fields.limit שדות (1,000 כברירת מחדל).
category: data
order: 20
---
## איך רואים את זה

כתיבות נכשלות עם:

```
Limit of total fields [1000] has been exceeded
```

**קטלוג הנתונים** מראה כמה שדות יש לכל index pattern; ה**יועץ** מזהיר ב-80% מהמגבלה.

## למה

Dynamic mapping מוסיף שדה לכל מפתח חדש במסמכים. Logs עם מפתחות חופשיים (headers, ‏labels, ‏JSON payloads) מוסיפים שדות בלי סוף. כל שדה גם תופס heap ומאט חיפושים.

## לתקן

1. **למפות רק את מה שמחפשים.** ב-index template, ‏`dynamic: false` משאיר מפתחות שלא ממופים ב-`_source` (הם עדיין חוזרים בתוצאות, אבל אי אפשר לחפש בהם):

   ```
   PUT _index_template/my-logs
   {
     "index_patterns": ["my-logs-*"],
     "template": { "mappings": { "dynamic": false, "properties": { "@timestamp": { "type": "date" }, "message": { "type": "text" } } } }
   }
   ```

2. **מפתחות חופשיים בשדה אחד:** שדה `flattened` מחזיק כל מפתח כשדה אחד.
3. **רק indices חדשים:** אי אפשר להסיר mapping מ-index קיים. ב-data stream משנים את ה-template ואז עושים rollover: ‏`POST my-logs/_rollover`.

רק כפתרון זמני (זה מזיז את הבעיה), מעלים את המגבלה ב-index הנוכחי:

```
PUT my-logs-000007/_settings
{ "index.mapping.total_fields.limit": 2000 }
```
