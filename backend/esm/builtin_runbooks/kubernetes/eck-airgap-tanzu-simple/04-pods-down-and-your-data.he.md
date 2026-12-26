---
topic: Pods שנפלו
---

# כש-pods של Elasticsearch נופלים: מה קורה למידע, ומה עושים

נכתב ב-2026-12-02, ל-cluster שנבנה לפי [01-deploy.md](01-deploy.md) ‏(`es-prod` ב-namespace ‏`elastic`).

**התשובה הקצרה:** המידע לא נעלם. Pods הם חד-פעמיים; המידע נמצא על ה-persistent volumes, שמחזיקים מעמד יותר מה-pods, מבעיות image, מהפעלה מחדש של nodes ואפילו מה-operator. מאבדים מידע רק אם ה-volumes עצמם נמחקים או שהאחסון שמתחתם נכשל.

## איך החלקים מתחברים

| שכבה | ב-cluster הזה | אם היא נעלמת |
| --- | --- | --- |
| אובייקט `Elasticsearch` | `es-prod` | ‏ECK מפסיק לנהל אותו. עם `volumeClaimDeletePolicy: DeleteOnScaledownOnly` (הוגדר ב-01), ה-PVCs נשארים גם אם האובייקט הזה נמחק |
| ה-operator של ECK | `elastic-operator-0` | שום דבר לא קורה למידע. Pods שרצים ממשיכים לרוץ; אף אחד לא מתקן אותם עד שה-operator חוזר |
| StatefulSet ← Pods | `es-prod-es-default-0/1/2` | נוצרים מחדש עם **אותו שם**, וכל אחד מתחבר שוב ל-PVC שלו |
| PVC ← PV ← דיסק | `elasticsearch-data-es-prod-es-default-0/1/2` ← דיסק vSphere CNS | **זה המידע.** הוא שורד את כל מה שמעליו |

Pod שחוזר, `es-prod-es-default-1`, תמיד מקבל בחזרה את ה-PVC ‏`elasticsearch-data-es-prod-es-default-1`. ‏Elasticsearch מוצא על הדיסק הזה את ה-indices ואת ה-cluster state שלו, ומצטרף שוב כאילו רק הופעל מחדש.

## תרחישים

- **ה-image חסום** (Harbor נפל, ה-image נמחק, הסיסמה של `regcred` שונתה): pods שכבר רצים ממשיכים לרוץ. גם pod שמופעל מחדש על אותו node בדרך כלל עולה בלי בעיה, כי ה-image שמור שם ב-cache. רק pod שנוחת על node חדש נתקע ב-`ImagePullBackOff`. המידע מחכה על ה-PVC שלו; כש-Harbor מתוקן, ה-pod עולה איתו.
- **Pod אחד נפל:** ה-cluster נהיה צהוב וממשיך לעבוד. לכל shard יש עותק על node אחר (ברירת המחדל של replica אחד), ו-2 מתוך 3 ה-nodes שיכולים להיות master עדיין מספיקים כדי לבחור master.
- **כל שלושת ה-pods נפלו:** ה-cluster לא זמין, אבל שלושת הדיסקים שלמים. כשה-pods חוזרים, ה-cluster נבנה שוב ממה שעל הדיסק. אין צורך לשחזר שום דבר.
- **Worker node של Tanzu מת:** ה-pod שלו לא יכול לעבור ל-node אחר, כי כלל ה-anti-affinity מתיר pod אחד של Elasticsearch לכל node. הוא נשאר `Pending` עד שה-node חוזר או ש-Tanzu מחליף אותו. דיסק ה-vSphere צריך קודם להתנתק מה-node המת; Kubernetes מחכה כ-6 דקות לפני שהוא מכריח את זה, ולכן event של `Multi-Attach` בינתיים הוא תקין.

## מתי מידע באמת אובד

1. **ה-PVCs נמחקים.** זה קורה עם `kubectl delete pvc`, במחיקת ה-namespace, או במחיקת אובייקט ה-`Elasticsearch` אם מדיניות ה-volume claim נשארה בברירת המחדל של ECK. עם ההגדרה הרגילה של ה-StorageClass ‏(`reclaimPolicy: Delete`), מחיקת PVC מוחקת גם את דיסק ה-vSphere.
2. **האחסון נכשל.** אובדן דיסק אחד אפשר לשרוד, כי ה-replicas נמצאים על nodes אחרים. אובדן של שניים או יותר אומר שחלק מה-shards אבדו, ורק snapshot מחזיר אותם.

PVCs הם לא גיבוי. הם שורדים נפילות של pods, אבל מחיקה בטעות או כשל של ה-datastore לוקחים אותם איתם.

## מה עושים כש-pods נופלים פתאום

**לא** מוחקים PVCs, את ה-namespace או את אובייקט ה-`Elasticsearch`, ולא "מתקינים מחדש כדי לתקן". אלה הפעולות היחידות כאן שבאמת הורסות מידע. במקום זה:

```bash
kubectl -n elastic get elasticsearch,pods,pvc          # what is down; PVCs must still say Bound
kubectl -n elastic describe pod es-prod-es-default-1   # Events at the bottom say why
kubectl -n elastic logs es-prod-es-default-1 -c elasticsearch --previous --tail=50
kubectl -n elastic-system logs sts/elastic-operator --tail=50
```

| מצב ה-pod | הסיבה הרגילה | התיקון |
| --- | --- | --- |
| `ImagePullBackOff` | אין גישה ל-Harbor, ה-image חסר, `regcred` שגוי | מתקנים את Harbor או את ה-secret; ה-pod עולה לבד |
| `Pending` | ה-node נפל או מלא, או שהדיסק עדיין מחובר ל-node מת | מחכים ל-node, או להחלפה של Tanzu; מפנים מקום |
| `CrashLoopBackOff` | דיסק מלא, שינוי הגדרות שגוי, זיכרון | קוראים את ה-logs; מתקנים את הסיבה; מגדילים את הדיסק אם הוא מלא |
| `OOMKilled` | אין מספיק זיכרון | מגדילים את הזיכרון ב-`elasticsearch.yaml` ועושים apply |

אחרי שהסיבה תוקנה, ECK מחזיר את ה-pods על הדיסקים שלהם. עוקבים אחרי התקינות שעוברת מאדום לצהוב לירוק כשה-shards מתאוששים.

## שלוש הגנות ששווה שיהיו

1. **להגן על הדיסקים ממחיקה.** בודקים את העמודה `RECLAIM POLICY` ב-`kubectl get pv`. אם כתוב בה `Delete`, מעבירים את שלושת ה-volumes של Elasticsearch ל-`Retain`:
   ```bash
   for pv in $(kubectl get pvc -n elastic -o jsonpath='{.items[*].spec.volumeName}'); do
     kubectl patch pv $pv -p '{"spec":{"persistentVolumeReclaimPolicy":"Retain"}}'
   done
   ```
2. **לצלם snapshots לאחסון מחוץ ל-cluster** ‏(NFS, או אחסון תואם S3 כמו MinIO), עם מדיניות snapshot יומית (SLM). זו ההגנה האמיתית היחידה מפני datastore שאבד או מחיקה בטעות. שלב 1 של [03-upgrade.md](03-upgrade.md) מגדיר את זה.
3. **להגן על ה-images ב-Harbor.** מוודאים שאף כלל retention של Harbor לא יכול למחוק tags של `elasticsearch`, ‏`kibana` או `eck-operator` שבשימוש; כלל immutable-tag על ה-project מונע את זה.
