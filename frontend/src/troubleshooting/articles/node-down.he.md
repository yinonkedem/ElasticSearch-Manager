---
title: השירות של node נעצר
summary: Node עזב את ה-cluster כי Elasticsearch נעצר בשרת שלו: למצוא למה, להפעיל אותו שוב, ולבדוק שה-cluster מתאושש.
category: nodes
order: 10
---
## איך רואים את זה

- בדף ה-cluster כתוב **"1 מתוך 3 nodes אינם ב-cluster"**: בדיקת הבריאות סופרת את ה-nodes כל 5 דקות. אחרי סריקת **Nodes**, ב**פעילות** מופיע שם ה-node: **"ה-node … עזב את ה-cluster"**.
- ה-cluster נהיה **צהוב** (חסרים חלק מה-replicas) או **אדום** (ל-primary shard לא היה replica).
- ב-Kibana Dev Tools, ‏`GET _cat/nodes?v` מציג node אחד פחות.

## התאוששות מהירה

בשרת של ה-node, כ-root:

```bash
systemctl status elasticsearch --no-pager
journalctl -u elasticsearch -n 200 --no-pager
tail -n 100 /var/log/elasticsearch/*.log
```

בדרך כלל ה-log אומר למה הוא נעצר: מחפשים בטבלה שלמטה ומתקנים את זה קודם. אחר כך מפעילים את השירות:

```bash
systemctl start elasticsearch
systemctl status elasticsearch --no-pager
```

ל-Elasticsearch לוקח דקה או שתיים לעלות. אחר כך, ב-Kibana Dev Tools:

```
GET _cat/nodes?v&h=name,ip,node.role,master,uptime
GET _cluster/health?wait_for_status=yellow&timeout=60s
GET _cat/recovery?v&active_only=true
```

ה-node חזר כשהוא מופיע ב-`_cat/nodes`. ה-shards שלו חוזרים לבד: הבריאות חוזרת לירוק כשה-recovery מסתיים (דקות עד שעות, לפי כמות המידע).

> [!WARNING]
> קודם קוראים את ה-log, ורק אחר כך מפעילים שוב. הפעלה חוזרת בלולאה בלי לתקן את הסיבה יכולה למלא את הדיסק ב-logs וב-heap dumps.

## למה הוא נעצר: מה ה-log אומר

| ב-log או ב-journal | הסיבה | מה עושים |
|---|---|---|
| `java.lang.OutOfMemoryError: Java heap space` | ה-heap התמלא | ראו [לחץ על ה-heap ו-circuit breakers](/troubleshooting/heap-memory). ה-JVM משאיר heap dump ‏(`*.hprof`) ב-`/var/lib/elasticsearch`: מוחקים אותו כדי לפנות דיסק |
| `Killed process … (java)` ב-`dmesg -T`, או `status=9/KILL` | Linux הרג אותו: נגמר ה-RAM בשרת | ה-heap הוא לכל היותר חצי מה-RAM של השרת (`/etc/elasticsearch/jvm.options.d/`). מחפשים תוכנות אחרות שתופסות זיכרון (`free -h`, ‏`top`) |
| `No space left on device` | הדיסק מלא | `df -h`. מפנים מקום ב-data path; אפשר למחוק logs ישנים (`/var/log/elasticsearch/*.gz`) ו-heap dumps. ראו [הדיסק מלא](/troubleshooting/disk-full) |
| `failed to obtain node locks` | תהליך Elasticsearch נוסף משתמש באותו data path | `ps -ef \| grep -i [e]lasticsearch`: עוצרים את התהליך העודף |
| `AccessDeniedException` | הבעלות על קבצים השתנתה (למשל נערכו או הועתקו כ-root) | `chown -R elasticsearch:elasticsearch /var/lib/elasticsearch /var/log/elasticsearch`. הקבצים ב-`/etc/elasticsearch` שייכים ל-`root:elasticsearch` והקבוצה צריכה לקרוא אותם |
| שגיאת keystore או certificate ‏(`keystore password`, ‏`.p12`, ‏`PKCS12`) | Certificate, או הסיסמה שלו ב-keystore, השתנו | `/usr/share/elasticsearch/bin/elasticsearch-keystore list`. ראו את ה-runbook להחלפת ה-certificates של ה-nodes |
| `max virtual memory areas vm.max_map_count [65530] is too low` | Bootstrap check | `sysctl -w vm.max_map_count=262144`, ואותה שורה בקובץ ב-`/etc/sysctl.d/` כדי שתישאר אחרי reboot |
| `master not discovered` או `failed to join` | ה-node רץ אבל לא מגיע לאחרים | פורט 9300 בין ה-nodes (firewall), ‏`discovery.seed_hosts` ו-`cluster.name` ב-`elasticsearch.yml` |
| `start operation timed out` | systemd ויתר לפני ש-Elasticsearch סיים לעלות | בודקים את ה-log: אולי הוא עדיין עולה. מגדילים את `TimeoutStartSec` ב-override של systemd אם הוא צריך יותר זמן |

אם ב-journal רואים רק שהשירות עלה ונעצר, הסיבה נמצאת ב-`/var/log/elasticsearch/<cluster name>.log`.

## לוודא שהוא עולה אחרי reboot

```bash
systemctl is-enabled elasticsearch
systemctl enable elasticsearch
```

## אם השרת עצמו נפל

- **צהוב:** לכל shard של ה-node היה replica במקום אחר, אז חיפושים וכתיבות ממשיכים. אחרי דקה Elasticsearch מתחיל להעתיק replicas חדשים ל-nodes האחרים. אם השרת יחזור בקרוב, אפשר לחכות יותר לפני ההעתקה, כדי שפחות מידע יזוז:

  ```
  PUT */_settings
  {
    "index.unassigned.node_left.delayed_timeout": "30m"
  }
  ```

- **אדום:** ל-primary shard לא היה replica. המידע שלו חוזר יחד עם ה-node. לא מקצים primary ריק (`allocate_empty_primary`): זה זורק את המידע. אם השרת אבד לגמרי, משחזרים את ה-indices האלה מ-snapshot.

## הפעלה מחדש מתוכננת, לא קריסה

לפני הפעלה מחדש של node בכוונה, מונעים את העתקת ה-replicas, ואחר כך מחזירים את ההקצאה:

```
PUT _cluster/settings
{ "persistent": { "cluster.routing.allocation.enable": "primaries" } }
POST _flush
```

```
PUT _cluster/settings
{ "persistent": { "cluster.routing.allocation.enable": null } }
```

אם שוכחים את הצעד האחרון, ה-cluster נשאר צהוב: הדף מוצא את זה תחת [ה-cluster אדום או צהוב](/troubleshooting/cluster-red-yellow), עם כפתור **ביצוע**.
