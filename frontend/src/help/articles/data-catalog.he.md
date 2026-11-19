---
title: קטלוג הנתונים
summary: כל index pattern בכל cluster: מסננים, חיפוש שדות, והשדות, ה-template, ההיסטוריה, ה-indices, הגדילה והשימוש בדיסק של index pattern.
audience: viewer
order: 120
---
**קטלוג נתונים** מקבץ כל index בכל cluster ל-index patterns (data stream, rollover alias, ה-indices של template אחד, או indices יומיים עם אותו שם).

## Index patterns

מסננים לפי **סביבה**, **Cluster**, **מבנה** (data stream, alias, עצמאי...), **Index mode** (standard, logsdb, time_series, lookup), **תוכן** (לוגים, מטריקות, חיפוש...), **בעלים** (פרויקט, או **ללא בעלים**), ו**השם מכיל…**. **מערכת** מציג גם את ה-indices הפנימיים של Elasticsearch.

סימונים על שורה:

- **קרוב למגבלת השדות**: ה-mapping קרוב למגבלת השדות שלו.
- התנגשויות: לשדה יש סוגים שונים ב-indices שונים.
- **dynamic**: שדות שה-template לא מגדיר, שהמסמכים הוסיפו בעצמם.

## חיפוש שדות

**חיפוש שדות** מוצא שדה בכל index בכל cluster: למשל `customer_id`, עם הסוג שלו בכל מקום. **שם מדויק** מוצא רק את השם הזה. שדה עם סוגים שונים במקומות שונים מסומן.

## הדף של index pattern

- **שדות**: כל שדה, הסוג שלו, ומאיפה הוא בא (ה-template, dynamic template, או נוסף ע״י מסמך).
- **Template**: ה-template שיוצר את ה-indices, והשדות שהמסמכים הוסיפו מעבר לו (drift).
- **היסטוריה**: כל גרסת mapping, שדה אחרי שדה: מה נוסף, מה הוסר ומה שינה סוג, ומתי.
- **Indices**: ה-indices שמאחורי ה-pattern.
- **גדילה**: גודל, מסמכים וכתיבה לאורך זמן.
- **שימוש בדיסק**: לפי שדה, לפי בקשה (צריך את ה-role `esm_disk_usage` ב-cluster).
- **דוגמאות מסמכים**: כמה מסמכים אמיתיים, למנהלים בלבד, כשצוות ה-DBA הדליק את התצוגה.

מנהלים יכולים גם לתת ל-pattern בעלים: **החלפת בעלים…**.
