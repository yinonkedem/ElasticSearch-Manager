---
title: בקשות שנדחו (HTTP 429)
summary: כשתור הכתיבה או החיפוש של node מלא, Elasticsearch דוחה בקשות; הלקוחות צריכים להאט, וה-node צריך לעמוד בקצב.
category: resources
order: 40
---
## איך רואים את זה

לקוחות מקבלים HTTP 429 עם `es_rejected_execution_exception` ‏("rejected execution … queue capacity"), או ש-Logstash ו-Beats כותבים ב-log שהם מנסים שוב.

## לראות איפה

```
GET _cat/thread_pool?v&h=node_name,name,active,queue,rejected,completed&s=rejected:desc
GET _nodes/stats/indexing_pressure?filter_path=nodes.*.name,nodes.*.indexing_pressure.memory.total
```

מוני ה-rejected סופרים מאז שה-node עלה: משווים שתי קריאות בהפרש של כמה דקות כדי לראות אם זה עדיין קורה. (‏`indexing_pressure` קיים מגרסה 7.9.)

## לתקן

- **ה-node לא עומד בקצב:** רוב הדחיות באות יחד עם [CPU גבוה](/troubleshooting/high-cpu) או [לחץ על ה-heap](/troubleshooting/heap-memory). מתקנים אותם קודם.
- **גודל ה-bulk:** בערך 5 עד 15 MB לכל bulk request, ופחות לקוחות שכותבים במקביל.
- **ניסיון חוזר עם השהיה:** Logstash ו-Beats מנסים שוב לבד. התוכנות שלכם צריכות לנסות שוב אחרי 429 עם השהיה שגדלה, לא מיד.
- **לפזר את הכתיבה:** index שכולם כותבים אליו עם primary shard אחד שם את כל העבודה על node אחד. יותר primaries מפזרים אותה.

> [!NOTE]
> הגדלת התורים של ה-thread pools מסתירה את הבעיה ותופסת יותר heap. Elastic ממליצה לא לעשות את זה.
