---
title: לחץ על ה-heap ו-circuit breakers
summary: Heap כמעט מלא הופך node לאיטי, גורם לו לדחות בקשות עם circuit_breaking_exception ‏(HTTP 429), ועלול לעצור אותו.
category: resources
order: 20
---
## איך רואים את זה

- בקשות נכשלות עם `circuit_breaking_exception` ‏("[parent] Data too large"), ‏HTTP 429.
- ה-heap של node נשאר מעל 85% בגרף שלו, חיפושים נהיים איטיים, וב-log רואים garbage collections ארוכים (`[gc][…] overhead`).
- במקרה הגרוע ה-node נעצר עם `OutOfMemoryError`: ראו [השירות של node נעצר](/troubleshooting/node-down).

## לראות את זה

```
GET _cat/nodes?v&h=name,heap.percent,heap.max,ram.percent,cpu
GET _nodes/stats/breaker?filter_path=nodes.*.name,nodes.*.breakers.*.tripped,nodes.*.breakers.*.estimated_size
GET _cat/fielddata?v&s=size:desc
```

## הסיבות הנפוצות

- **יותר מדי shards:** כל shard תופס זיכרון. ראו [יותר מדי shards](/troubleshooting/too-many-shards).
- **חיפושים כבדים:** aggregations עם `size` גדול, ‏`terms` על שדות עם הרבה ערכים, או דפי תוצאות ענקיים. ראו [CPU גבוה וחיפושים איטיים](/troubleshooting/high-cpu) כדי למצוא ולבטל אותם.
- **Fielddata:** מיון או aggregation על שדה `text` טוענים את כולו ל-heap. משתמשים בשדה `keyword` במקום.
- **Bulk requests ענקיים:** שומרים על bulk של בערך 5 עד 15 MB.

## הקלה מהירה

משחררים את ה-cache של fielddata (הוא מתמלא שוב עם אותם חיפושים, אז מתקנים גם את הסיבה):

```
POST _cache/clear?fielddata=true
```

הדף מציע את זה עם **ביצוע** ל-node שיש עליו לחץ heap.

## גודל ה-heap

ה-heap מוגדר ב-`/etc/elasticsearch/jvm.options.d/` (למשל בקובץ `heap.options`): ‏`-Xms` ו-`-Xmx` שווים, לכל היותר חצי מה-RAM של השרת, ולכל היותר בערך 31 GB. בודקים עם מה כל node רץ:

```
GET _nodes/jvm?filter_path=nodes.*.name,nodes.*.jvm.mem.heap_max_in_bytes
```

כדי לשנות אותו צריך להפעיל את ה-node מחדש: node אחד בכל פעם (ראו הפעלה מחדש מתוכננת ב-[השירות של node נעצר](/troubleshooting/node-down)).
