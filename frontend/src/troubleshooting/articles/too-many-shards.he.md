---
title: יותר מדי shards
summary: אי אפשר ליצור indices חדשים כי ה-cluster הגיע למגבלת ה-shards שלו (1,000 לכל data node כברירת מחדל).
category: health
order: 20
---
## איך רואים את זה

כתיבות או יצירת index נכשלות עם:

```
this action would add [2] shards, but this cluster currently has [999]/[1000] maximum normal shards open
```

הרבה shards קטנים גם תופסים heap בכל node ומאטים את ה-cluster.

## לראות איפה ה-shards

```
GET _cluster/health?filter_path=active_shards,unassigned_shards,number_of_data_nodes
GET _cluster/settings?include_defaults=true&filter_path=*.cluster.max_shards_per_node
GET _cat/indices?v&h=index,pri,rep,docs.count,pri.store.size&s=pri.store.size:asc
```

האחרונה מציגה קודם את ה-indices הקטנים: עשרות indices יומיים זעירים הם הסיבה הרגילה. בדיקות ה-**Shards** של ה**יועץ** ו-**דוחות → קיבולת** מראים את אותו הדבר לפי index pattern.

## לתקן

1. **למחוק את מה שכבר לא צריך** (אם יש ספק, קודם snapshot): `DELETE old-logs-2025.*`
2. **פחות replicas במידע שאפשר לשחזר:** `PUT old-logs-*/_settings { "index.number_of_replicas": 0 }`
3. **פחות indices, גדולים יותר:** rollover לפי גודל (data stream עם lifecycle policy, בערך 10 עד 50 GB לכל primary shard) במקום index לכל יום. מאחדים indices יומיים ישנים לחודשיים עם `_reindex`, או עושים להם shrink.
4. **פחות primaries לכל index:** ‏`number_of_shards` ב-template; primary אחד מספיק לרוב ה-indices מתחת ל-50 GB.

רק כפתרון זמני, מעלים את המגבלה, ומחזירים אותה כשיש פחות shards:

```
PUT _cluster/settings
{ "persistent": { "cluster.max_shards_per_node": 1200 } }
```
