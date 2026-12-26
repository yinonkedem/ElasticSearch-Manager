---
title: ES Manager לא מגיע ל-cluster
summary: ה-cluster מוצג כלא זמין, עם credentials שנדחו או עם שגיאת איסוף: לברר אם הבעיה ב-cluster, ברשת או בחשבון.
category: portal
order: 10
---
## קודם: האם ה-cluster עצמו נפל?

ES Manager מנסה את כל הכתובות שרשומות ל-cluster, אחת אחרי השנייה: node אחד שנפל לא עוצר אותו. כשאף אחת לא עונה, בודקים את השרתים: ראו [השירות של node נעצר](/troubleshooting/node-down).

מ-Kibana, או משרת של ה-cluster:

```bash
curl -sk -u elastic https://localhost:9200/_cluster/health?pretty
```

## אחר כך: מה ES Manager אומר

פותחים את **ניהול → Clusters → עריכה → בדיקת חיבור**. הבדיקה אומרת מה הבעיה:

| מה כתוב | מה עושים |
|---|---|
| לא זמין, או timeout | הרשת בין ה-pods של הפורטל לפורט 9200 של ה-nodes (firewall, ‏DNS). ייתכן שכתובות ה-nodes השתנו |
| שגיאת certificate | ה-CA בהגדרות ה-cluster הוא לא זה שחתם על ה-certificates של ה-nodes (האם הם הוחלפו?). ל-CA פנימי ישן יותר, נסו את הבדיקה **מקלה** |
| ‏401, ה-credentials נדחו | הסיסמה של `esm-monitor` שונתה או שהמשתמש הוסר: מגדירים שוב את הסיסמה בהגדרות ה-cluster |
| אין הרשאה (403) לחלק מהיכולות | ל-role ‏`esm_monitor` חסרה הרשאה: ה-Overview של ה-cluster מפרט איזו |

כש-certificate של node עומד לפוג, או הוחלף:

```bash
openssl s_client -connect es-node1.example.local:9200 </dev/null 2>/dev/null | openssl x509 -noout -subject -enddate
```

## לראות בדיוק מה איסוף אחד עושה

```bash
kubectl -n esm exec deploy/esm-worker -- esm collect-once --cluster <the cluster's short name>
```
