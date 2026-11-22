---
title: ה-clusters ודף של cluster
summary: מבט על ה-clusters: כל cluster במבט אחד. הדף של cluster: nodes, indices, templates, מחזור חיים, snapshots, אבטחה והגדרות.
audience: viewer
order: 110
---
## מבט על ה-clusters

דף הפתיחה של צוות ה-DBA ושל הצופים: כרטיס לכל cluster בסביבה הזאת, שמתרענן כל 30 שניות.

בכל כרטיס: מצב הבריאות (ירוק, צהוב, אדום), גרסת Elasticsearch, הרישיון ומתי הוא פג, nodes, indices, גודל, מסמכים, shards שלא הוקצו, כמה נכתב, ומתי ה-cluster נאסף לאחרונה. **דורש תשומת לב** מסמן cluster שאינו ירוק, שלא עונה, או שהרישיון שלו פג בקרוב.

## Cluster

פותחים כרטיס כדי לראות הכול על ה-cluster:

| לשונית | מה יש בה |
|---|---|
| **סקירה** | בריאות, הדיסק וה-heap של ה-node המלא ביותר, shards, גרפים של כתיבה וחיפוש לאורך זמן |
| **דוח** | כל index לפי מערכת ו-pattern, עם הפרויקט, האחסון לפי חודש והדיסק שנשאר: ראו [דוח ה-cluster](/help/cluster-report). **סריקה עכשיו** אוספת את ה-cluster מיד |
| **Nodes** | כל node: תפקידים, tier, גרסה, דיסק, heap, CPU |
| **Indices** | כל index: בריאות, מסמכים, גודל, shards, שלב במחזור החיים |
| **Data streams** | כל data stream, ה-backing indices שלו וה-template שלו |
| **Templates** | Index templates ו-component templates, ואילו index patterns הם יוצרים |
| **מחזור חיים** | מדיניות ILM, ו-indices בשגיאת lifecycle |
| **Snapshots** | Snapshot repositories וה-snapshots האחרונים שלהם, מדיניות SLM |
| **אבטחה** | משתמשים, roles, role mappings ו-API keys (עם התפוגה שלהם) |
| **הגדרות** | הגדרות cluster ששונות מברירת המחדל |

גם הפעילות של ה-cluster (מה השתנה ומי עשה את זה) והממצאים של היועץ עליו מופיעים בדף שלו.

> [!NOTE]
> ES Manager קורא את ה-clusters עם חשבון לקריאה בלבד, כל 30 שניות עד 15 דקות, לפי מה שהוא קורא. הוא אף פעם לא משנה cluster בעצמו.
