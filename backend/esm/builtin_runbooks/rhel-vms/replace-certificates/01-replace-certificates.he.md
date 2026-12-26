---
topic: תעודות (certificates)
---

# Runbook: החלפת ה-certificates של ה-nodes של Elasticsearch בשרתי RHEL ‏(אותו CA)

מחליפים את `old_cert.p12` ב-`new_cert.p12` בכל node, ב-rolling restart אחד. ה-CA נשאר אותו CA, ולכן `trust.p12` לא משתנה. קובץ PDF להעברה ל-air gap: ‏[pdf/01-replace-certificates.pdf](pdf/01-replace-certificates.pdf).

**איך משתמשים ב-runbook הזה**

- מריצים הכול כ-root, ב-bash, על ה-node שעובדים עליו.
- מעתיקים **בלוק קוד אחד בכל פעם**. הרבה פקודות מבקשות סיסמה, והדבקה של שני בלוקים יחד תכניס את הפקודה הבאה לשדה הסיסמה.
- ‏`curl` מבקש את הסיסמה של המשתמש `elastic`. ‏`openssl` ו-`keytool` מבקשים את הסיסמה של הקובץ שנקרא.
- הנתיבים מניחים התקנת DEB או RPM, עם קבצי ה-certificate ישירות ב-`/etc/elasticsearch`.

## חלק A. הכנת כל ה-nodes (בלי השבתה)

עושים את חלק A בכל ה-nodes לפני שמפעילים מחדש אחד מהם.

### A1. הגדרת המשתנים

> **למה:** הפקודות האחרות משתמשות בשמות הקצרים האלה, כך שמקלידים את שם השרת ואת נתיב הקובץ רק כאן. הערכים קיימים רק בטרמינל הנוכחי ולא משנים שום דבר ב-Elasticsearch.

| משתנה | מה כותבים | דוגמה |
| --- | --- | --- |
| `NODE` | השם המלא של השרת שנמצאים עליו עכשיו. הוא חייב להיות שם שכתוב בתוך ה-certificate ‏(SAN). לא כותבים `localhost`, ‏`https://` או פורט. | `es-node1.company.local` |
| `PFX` | הנתיב המלא של קובץ ה-PFX החדש של ה-node **הזה**, איפה שהעתקתם אותו בשרת הזה. | `/root/es-node1.pfx` |

כדי למצוא את שני הערכים, מריצים את זה:

```bash
hostname -f
ls -l /root/*.pfx
```

כדי לראות אילו שמות ה-certificate הנוכחי מקבל, מריצים את זה:

```bash
echo | openssl s_client -connect $(hostname -f):9200 2>/dev/null > /tmp/cur.pem
openssl x509 -in /tmp/cur.pem -noout -ext subjectAltName
```

**עורכים את שני הערכים האלה**, ואז מריצים את הבלוק. עושים את זה בכל node עם הערכים שלו.

```bash
export NODE=node1.example.com
export PFX=/root/node1.pfx
```

את הבלוק הזה מריצים כמו שהוא. לא עורכים אותו.

```bash
export CT="Content-Type: application/json"
export ES=https://$NODE:9200
export W=/root/es-cert-change
export ESH=/usr/share/elasticsearch
mkdir -p -m 700 $W
```

אם פותחים טרמינל חדש מאוחר יותר, מריצים שוב את שני הבלוקים האחרונים של A1.

### A2. בדיקה ש-trust.p12 מכיל את ה-CA

> **למה:** ‏`trust.p12` הוא רשימת ה-CAs שה-node הזה סומך עליהם. הוא חייב להכיל את ה-CA שחתם על ה-certificates החדשים, אחרת ה-nodes יסרבו לדבר זה עם זה. השלב הזה רק קורא את הקובץ.

משתמשים בסיסמה של ה-**truststore**. סיסמה שגויה או ריקה נותנת שגיאה, או רשימה עם 0 רשומות.

```bash
$ESH/jdk/bin/keytool -list -v -keystore /etc/elasticsearch/trust.p12 | tee $W/trust.txt
```

```bash
grep -E 'Alias|Owner|Issuer|CA:' $W/trust.txt
```

**מה אמור להופיע:** לפחות רשומה אחת עם `CA:true`. אם רואים רק שמות של nodes, עוצרים: צריך להוסיף קודם את ה-CA.

אם לא יודעים את הסיסמה של ה-truststore, זה מדפיס אותה על המסך:

```bash
$ESH/bin/elasticsearch-keystore show xpack.security.transport.ssl.truststore.secure_password
```

### A3. בדיקת ה-certificate החדש

> **למה:** זה מוכיח, לפני כל הפעלה מחדש, ש-`trust.p12` סומך על ה-certificate החדש ושאפשר להשתמש בו גם כשרת וגם כלקוח. ה-nodes צריכים את שניהם, כי הם מתחברים זה לזה בשני הכיוונים.

מייצאים את ה-certificates. שום private key לא נכתב.

```bash
openssl pkcs12 -in /etc/elasticsearch/trust.p12 -nokeys -out $W/trust.pem
```

```bash
openssl pkcs12 -in $PFX -clcerts -nokeys -out $W/node.pem
```

```bash
openssl pkcs12 -in $PFX -nokeys -out $W/all.pem
```

```bash
cd $W
openssl verify -partial_chain -purpose sslserver -CAfile trust.pem -untrusted all.pem node.pem
openssl verify -partial_chain -purpose sslclient -CAfile trust.pem -untrusted all.pem node.pem
```

**מה אמור להופיע:** ‏`node.pem: OK` פעמיים. אם אחת מהן נכשלת, עוצרים ולא מפעילים מחדש אף node. שגיאת "unsuitable certificate purpose" אומרת שצוות ה-CA צריך להנפיק את ה-certificate מחדש עם serverAuth וגם clientAuth.

```bash
openssl x509 -in $W/node.pem -noout -subject -issuer -enddate -ext subjectAltName
```

**מה אמור להופיע:** השם של ה-node הזה עצמו, תאריך התפוגה החדש, וכל שם שרת או IP שהלקוחות משתמשים בהם כדי להגיע אליו.

### A4. גיבוי ההגדרות והעתקת ה-certificate החדש

> **למה:** הגיבוי הוא מה שמשמש ל-rollback. ה-certificate החדש מונח ליד הישן, אבל Elasticsearch מתעלם ממנו עד שההגדרות משתנות בשלב B4.

מריצים את הגיבוי פעם אחת בלבד, לפני כל שינוי.

```bash
cp -a /etc/elasticsearch /root/es-config-backup
chmod 700 /root/es-config-backup
```

```bash
cp $PFX /etc/elasticsearch/new_cert.p12
chown root:elasticsearch /etc/elasticsearch/new_cert.p12
chmod 640 /etc/elasticsearch/new_cert.p12
ls -l /etc/elasticsearch/*.p12
```

לא דורסים ולא מוחקים את `old_cert.p12`. ה-node שרץ עדיין משתמש בו.

## חלק B. הפעלה מחדש של node אחד בכל פעם

> **אזהרה:** מסיימים את B1 עד B8 ב-node אחד לפני שמתחילים את הבא. את ה-master הנבחר עושים אחרון. ‏Indices בלי replicas לא זמינים כל עוד ה-node שלהם למטה.

### B1. בדיקה שה-cluster ירוק

> **למה:** ירוק אומר שלכל shard יש את כל העותקים שלו. רק אז בטוח להוריד node אחד, כי ה-nodes האחרים עדיין מחזיקים עותק של המידע שלו.

```bash
curl --cacert $W/trust.pem -u elastic "$ES/_cluster/health?pretty"
```

```bash
curl --cacert $W/trust.pem -u elastic "$ES/_cat/master?v"
```

**מה אמור להופיע:** ‏`"status" : "green"`. הפקודה השנייה מראה איזה node הוא ה-master. אם `curl` מדווח על אי-התאמה בשם השרת, מגדירים את `NODE` לשם שנמצא ב-certificate הנוכחי.

### B2. הגבלת הקצאת ה-shards ו-flush

> **למה:** זה מונע מה-cluster לבנות מחדש את ה-replicas של ה-node שנעצר על nodes אחרים, מה שהיה יוצר עומס כבד על הדיסק והרשת בשביל הפעלה מחדש קצרה. ה-flush כותב לדיסק את המידע האחרון, כך שההתאוששות מהירה יותר.

```bash
echo '{"persistent":{"cluster.routing.allocation.enable":"primaries"}}' > $W/off.json
echo '{"persistent":{"cluster.routing.allocation.enable":null}}' > $W/on.json
```

```bash
curl --cacert $W/trust.pem -u elastic -X PUT "$ES/_cluster/settings" -H "$CT" -d @$W/off.json
```

```bash
curl --cacert $W/trust.pem -u elastic -X POST "$ES/_flush"
```

**מה אמור להופיע:** ‏`"acknowledged":true`, ואחר כך תוצאת flush עם `"failed":0`.

### B3. עצירת ה-node

> **למה:** ‏Elasticsearch קורא את ההגדרות ואת הסיסמאות שלו רק כשהוא עולה, ולכן צריך להפעיל את ה-node מחדש כדי שישתמש בהן. ה-nodes האחרים ממשיכים לענות לבקשות.

```bash
systemctl stop elasticsearch
```

### B4. הפניית ההגדרות ל-certificate החדש

> **למה:** זה אומר ל-Elasticsearch להשתמש בקובץ החדש ל-HTTP (לקוחות, פורט 9200) ול-transport (בין ה-nodes, פורט 9300).

זה משנה רק את שתי שורות ה-keystore.

```bash
sed -i '/ssl.keystore.path/s/old_cert.p12/new_cert.p12/' /etc/elasticsearch/elasticsearch.yml
grep -E 'ssl.(keystore|truststore).path' /etc/elasticsearch/elasticsearch.yml
```

**מה אמור להופיע** (רק משווים, לא מדביקים):

```yaml
xpack.security.http.ssl.keystore.path: new_cert.p12
xpack.security.http.ssl.truststore.path: trust.p12
xpack.security.transport.ssl.keystore.path: new_cert.p12
xpack.security.transport.ssl.truststore.path: trust.p12
```

### B5. שמירת הסיסמה של ה-PFX החדש

> **למה:** קובץ PFX מוגן בסיסמה. ‏Elasticsearch שומר את הסיסמה הזו ב-keystore המוצפן שלו, וצריך אותה כדי לפתוח את הקובץ החדש כשהוא עולה.

מדלגים על השלב הזה אם ל-PFX החדש יש אותה סיסמה כמו ל-`old_cert.p12`. עונים `y` כשנשאלים אם לדרוס. לא משנים את הסיסמאות של ה-truststore.

```bash
$ESH/bin/elasticsearch-keystore add xpack.security.http.ssl.keystore.secure_password
```

```bash
$ESH/bin/elasticsearch-keystore add xpack.security.transport.ssl.keystore.secure_password
```

### B6. הפעלת ה-node

> **למה:** ה-node טוען את ה-certificate החדש ומצטרף שוב ל-cluster. ה-nodes שעדיין משתמשים ב-certificate הישן מקבלים אותו, כי שני ה-certificates באים מאותו CA.

```bash
systemctl start elasticsearch
```

```bash
curl --cacert $W/trust.pem -u elastic "$ES/_cat/nodes?v"
```

**מה אמור להופיע:** כל ה-nodes מופיעים ברשימה, כולל זה. זה יכול לקחת דקה או שתיים. אם ה-node לא חוזר, עוברים לחלק D.

### B7. בדיקה שה-certificate החדש בשימוש

> **למה:** זה שואל את ה-node שרץ איזה certificate הוא מציג בכל פורט, ומשווה לקובץ החדש.

```bash
for p in 9200 9300; do
echo | openssl s_client -connect $NODE:$p 2>/dev/null | openssl x509 -noout -serial -enddate
done
openssl x509 -in $W/node.pem -noout -serial -enddate
```

**מה אמור להופיע:** אותו serial number ואותו תאריך תפוגה שלוש פעמים.

### B8. החזרת ההקצאה והמתנה לירוק

> **למה:** זה מבטל את שלב B2, כך שה-replicas על ה-node הזה נהיים שוב פעילים. אם מדלגים על ההמתנה ועוצרים את ה-node הבא מוקדם מדי, חלק מהמידע יכול להפוך ללא זמין.

```bash
curl --cacert $W/trust.pem -u elastic -X PUT "$ES/_cluster/settings" -H "$CT" -d @$W/on.json
```

```bash
curl --cacert $W/trust.pem -u elastic "$ES/_cluster/health?wait_for_status=green&timeout=300s"
```

**מה אמור להופיע:** ‏`"status":"green"` ו-`"timed_out":false`. אם היה timeout, מריצים שוב את הפקודה השנייה. אחר כך ממשיכים עם B1 ב-node הבא.

## חלק C. אחרי שכל ה-nodes הסתיימו

### C1. בדיקת שגיאות ובדיקת הלקוחות

> **למה:** זה מוצא nodes או לקוחות שלא מצליחים להתחבר עם ה-certificate החדש, כל עוד עדיין קל לעשות rollback.

מריצים את זה בכל node.

```bash
journalctl -u elasticsearch --since today | grep -iE 'SSLHandshake|PKIX'
grep -iE 'SSLHandshake|PKIX' /var/log/elasticsearch/*.log
```

**מה אמור להופיע:** אין שגיאות חדשות מאז ההפעלה מחדש האחרונה. בודקים גם ש-Kibana, ‏Logstash, ‏Beats והאפליקציות שלכם עדיין מתחברים. רק לקוחות שמשתמשים ב-certificate הישן של ה-node עצמו, או ב-fingerprint שלו, צריכים שינוי.

### C2. איסוף ה-serial numbers הישנים בשביל צוות האבטחה

> **למה:** ה-serial number מזהה כל certificate בדיוק, כך שצוות האבטחה מבטל רק את הישנים.

מריצים את זה בכל node.

```bash
openssl pkcs12 -in /etc/elasticsearch/old_cert.p12 -clcerts -nokeys -out $W/old.pem
```

```bash
openssl x509 -in $W/old.pem -noout -subject -serial
```

מחכים כמה ימים, ואז שולחים להם את ה-serial numbers עם ההודעה הזו:

> נא לבטל (revoke) רק את ה-certificates הישנים של ה-nodes של Elasticsearch שמפורטים כאן. כל ה-nodes הועברו ל-certificates החדשים. ה-CA המנפיק (root ו-intermediate) חייב להישאר פעיל, כי ה-certificates החדשים תלויים בו.

### C3. ניקוי

> **אזהרה:** מוחקים רק את ה-certificate הישן, את הקבצים הזמניים ואת העותק הנוסף ב-`/root`. **אף פעם לא מוחקים את `new_cert.p12` או את `trust.p12` מ-`/etc/elasticsearch`.** ‏Elasticsearch קורא אותם בכל הפעלה, ובלעדיהם ה-node לא יעלה.

עושים את זה בכל node, רק כשהכול עובד וכבר לא צריך rollback. שומרים עותק אחד של ה-PFX החדש ושל הסיסמה שלו במקום מאובטח, כמו כספת הסיסמאות שלכם.

```bash
grep -n old_cert /etc/elasticsearch/elasticsearch.yml
```

**מה אמור להופיע:** שום פלט. אם מופיעה שורה, עוצרים: ה-node הזה עדיין משתמש ב-certificate הישן.

‏`$PFX` הוא העותק הנוסף ב-`/root` שהגדרתם ב-A1.

```bash
rm -f /etc/elasticsearch/old_cert.p12
rm -rf /root/es-cert-change /root/es-config-backup
rm -f $PFX
```

```bash
ls -l /etc/elasticsearch/new_cert.p12 /etc/elasticsearch/trust.p12
```

**מה אמור להופיע:** שני הקבצים עדיין שם.

## חלק D. ‏Rollback ‏(node אחד)

משתמשים בזה אם node לא עולה או לא מצטרף שוב. לא ממשיכים ל-nodes אחרים עד שזה מתוקן.

קודם רואים את הסיבה. ‏"keystore password was incorrect" אומר שצריך לחזור על שלב B5.

```bash
journalctl -u elasticsearch -n 50 --no-pager
```

משחזרים את ההגדרות הישנות:

```bash
systemctl stop elasticsearch
cp -a /root/es-config-backup/elasticsearch.yml /etc/elasticsearch/
cp -a /root/es-config-backup/elasticsearch.keystore /etc/elasticsearch/
systemctl start elasticsearch
```

אחר כך מריצים את B8 כדי להחזיר את ההקצאה. ה-nodes האחרים מקבלים את ה-certificate הישן כי הוא בא מאותו CA.
