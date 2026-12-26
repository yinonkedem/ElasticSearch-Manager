---
title: שגיאות lifecycle ‏(ILM)
summary: Index בשגיאת lifecycle נשאר במקום (בלי rollover, בלי מחיקה) עד שהסיבה מתוקנת והשלב מורץ שוב.
category: data
order: 10
---
## לראות אילו indices ולמה

```
GET */_ilm/explain?only_errors=true&filter_path=indices.*.policy,indices.*.step,indices.*.failed_step,indices.*.step_info
GET .ds-*/_ilm/explain?only_errors=true&filter_path=indices.*.policy,indices.*.failed_step,indices.*.step_info
GET _ilm/status
```

השנייה היא ל-data streams, שה-indices שלהם מוסתרים. ‏`step_info` אומר מה נכשל.

## הסיבות הנפוצות

| השגיאה | מה עושים |
|---|---|
| `index.lifecycle.rollover_alias [x] does not point to index [y]`, או `setting [index.lifecycle.rollover_alias] for index [y] is empty or not defined` | ל-index אין write alias. נותנים לו: `POST _aliases { "actions": [ { "add": { "index": "y", "alias": "x", "is_write_index": true } } ] }`, או מגדירים `index.lifecycle.rollover_alias`. Data streams לא צריכים אף אחד מהם |
| `policy [x] does not exist` | יוצרים את ה-policy, או מפנים את ה-index ל-policy קיימת: `PUT y/_settings { "index.lifecycle.name": "x" }` |
| שלב shrink או allocate שלא מוצא node | ה-policy מבקשת nodes או attributes שאין: משנים את ה-policy |
| ‏`_ilm/status` אומר `STOPPED` | מישהו עצר את ILM: ‏`POST _ilm/start` |

## להריץ את השלב שוב

אחרי שהסיבה תוקנה:

```
POST my-index-000001/_ilm/retry
```

הדף מציע את זה עם **ביצוע** ל-indices שהוא מצא בשגיאה.
