---
title: CPU גבוה וחיפושים איטיים
summary: Node שה-CPU שלו כמעט מלא כל הזמן עונה לאט ומכניס בקשות לתור: לראות במה הוא עסוק, ולבטל חיפוש שיצא משליטה.
category: resources
order: 30
---
## לראות את זה

```
GET _cat/nodes?v&h=name,cpu,load_1m,heap.percent&s=cpu:desc
GET _nodes/hot_threads
GET _cat/thread_pool/search,write?v&h=node_name,name,active,queue,rejected
```

‏`hot_threads` מראה מה עושים ה-threads העמוסים ביותר. בדרך כלל אלה חיפושים (`search`), כתיבה (`write`, ‏`bulk`) או merges ‏(`Lucene Merge Thread`).

## למצוא ולבטל חיפוש ארוך

```
GET _tasks?actions=*search*&detailed&group_by=none
```

מסתכלים על `running_time_in_nanos` ועל `description` (השאילתה). ה-id של ה-task הוא ה-`node:number` שלפניו. מבטלים אותו:

```
POST _tasks/oTUltX4IQMOUUVeiohTt8A:12345/_cancel
```

הדף מציע את זה עם **ביצוע** ל-node עם CPU עמוס: מקלידים את ה-id של ה-task.

אם הלקוחות שולחים header ‏`X-Opaque-Id`, הוא מופיע ב-task ואומר מי שלח את החיפוש.

## למצוא את החיפושים האיטיים לאורך זמן

ה-search slow log כותב חיפושים איטיים מסף מסוים ל-`/var/log/elasticsearch/*_index_search_slowlog.json`:

```
PUT my-index/_settings
{ "index.search.slowlog.threshold.query.warn": "5s", "index.search.slowlog.threshold.query.info": "2s" }
```

## כתיבה כבדה ו-merges

כש-`hot_threads` מראה merges, ה-node עסוק בכתיבה. Refresh ארוך יותר ב-indices שכותבים אליהם הרבה עוזר:

```
PUT my-logs-*/_settings
{ "index.refresh_interval": "30s" }
```

## Node אחד עמוס יותר מהאחרים

```
GET _cat/shards?v&h=index,shard,prirep,node,store&s=node
```

אם node אחד מחזיק את ה-shards העמוסים ביותר, מפזרים אותם: יותר primaries ל-index העמוס ביותר, או `index.routing.allocation.total_shards_per_node`. בדיקות ה-**Shards** של ה**יועץ** מראות חוסר איזון.
