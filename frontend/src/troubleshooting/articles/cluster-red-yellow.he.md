---
title: ה-cluster אדום או צהוב
summary: חלק מה-shards לא מוקצים. למצוא אילו ולמה, ולתקן את הסיבות הנפוצות.
category: health
order: 10
---
## מה הצבעים אומרים

- **צהוב:** כל ה-primary shards מוקצים, חלק מה-replicas לא. חיפושים וכתיבות עובדים, אבל נפילה של עוד node יכולה לאבד מידע.
- **אדום:** חלק מה-primary shards לא מוקצים. אי אפשר לחפש ב-indices שלהם או לכתוב אליהם במלואם.

## לראות אילו shards ולמה

```
GET _cluster/health
GET _cat/shards?v&h=index,shard,prirep,state,node,unassigned.reason&s=state
GET _cluster/allocation/explain
```

בלי body, ‏`allocation/explain` מסביר את ה-shard הראשון שלא מוקצה. עבור shard מסוים:

```
GET _cluster/allocation/explain
{ "index": "my-index", "shard": 0, "primary": false }
```

ב-Elasticsearch 8.7 ומעלה, ‏`GET _health_report` מסביר את הבעיה במילים פשוטות, עם התיקון.

## הסיבות הנפוצות

| מה `unassigned.reason` או ההסבר אומרים | מה עושים |
|---|---|
| `NODE_LEFT` | Node עזב: ראו [השירות של node נעצר](/troubleshooting/node-down) |
| `cluster.routing.allocation.enable` הוא `primaries` או `none` | ההקצאה נשארה מוגבלת אחרי הפעלה מחדש או שדרוג: מחזירים אותה (למטה). הדף מוצא את זה, עם **ביצוע** |
| `ALLOCATION_FAILED`, ‏"exceeded the maximum number of retries" | מתקנים את מה שנכשל (ההסבר אומר מה), ואז מנסים שוב: `POST _cluster/reroute?retry_failed=true`. הדף מציע את זה עם **ביצוע** |
| "above the low watermark" או "high watermark" | אין מספיק דיסק: ראו [הדיסק מלא](/troubleshooting/disk-full) |
| "a copy of this shard is already allocated to this node" ב-cluster של node אחד | Replica לא יכול להיות על אותו node עם ה-primary שלו: מגדירים שם 0 replicas, או מוסיפים node |
| "does not match index setting [index.routing.allocation…]" | Allocation filter על ה-index מוציא את כל ה-nodes: בודקים אותו ומסירים |
| "too many shards [x] allocated to this node" | `index.routing.allocation.total_shards_per_node` נמוך מדי למספר ה-nodes |

החזרת ההקצאה ל-all:

```
PUT _cluster/settings
{
  "persistent": { "cluster.routing.allocation.enable": null },
  "transient": { "cluster.routing.allocation.enable": null }
}
```

בלי replicas ב-cluster של node אחד:

```
PUT my-index/_settings
{ "index.number_of_replicas": 0 }
```

הסרת allocation filter שלא מתאים לאף node:

```
GET my-index/_settings?filter_path=*.settings.index.routing
PUT my-index/_settings
{ "index.routing.allocation.require._name": null }
```

> [!CAUTION]
> Index אדום שה-primary שלו אבד: לא משתמשים ב-`allocate_stale_primary` או ב-`allocate_empty_primary` אלא אם מסכימים לאבד מידע. מחזירים את ה-node, או משחזרים את ה-index מ-snapshot.

## לעקוב אחרי ההתאוששות

```
GET _cat/recovery?v&active_only=true
GET _cluster/health?wait_for_status=green&timeout=120s
```
