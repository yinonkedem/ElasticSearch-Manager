---
title: חיבור יומני ה-audit
summary: מי עשה מה: מאגר הטלמטריה, יומני ה-audit של ה-clusters, שליחתם, וחיבור כל stream.
audience: admin
order: 270
---
"מי עשה מה" מגיע מיומני ה-audit של האבטחה ב-clusters (ברישיונות Platinum ו-Enterprise). ES Manager קורא אותם כשמישהו לוחץ על **יומני audit** בדף של ה-cluster ששומר אותם (או כל דקה, באיסוף אוטומטי), סופר בקשות לפי משתמש ו-API key, שומר את האירועים החשובים, ומציין מי ביצע כל שינוי.

## 1. מאגר הטלמטריה

קודם **ניהול ← מאגר טלמטריה**: ה-cluster שבו ES Manager שומר את ההיסטוריה שמאחורי הגרפים ואת תוצאות יומני ה-audit. קובעים **תחילית לשמות**, **Replicas**, **רזולוציה מלאה למשך (ימים)** ו**שמירת היסטוריה למשך (ימים)**, ואז **בדיקה, הכנה ושמירה**.

## 2. יומני audit ב-clusters

בכל cluster, לפי המדריך `es-setup` שבחבילה:

1. מדליקים את יומן ה-audit (`xpack.security.audit.enabled`, עם rolling restart) עם מסנני האירועים המומלצים.
2. שולחים את יומן ה-audit ל-data stream באותה סביבה, עם ה-Elasticsearch module של Filebeat (או Elastic Agent).
3. נותנים ל-`esm-monitor` את ה-role `esm_audit_reader` ב-cluster שמחזיק את ה-stream.

## 3. חיבור ה-stream

**ניהול ← יומני audit** ← **חיבור audit stream**:

- **ה-cluster שמחזיק את ה-data stream של ה-audit**, ו**Data stream או index pattern** (בדרך כלל `logs-elasticsearch.audit-*`).
- **פורמט**: **לזהות לפי המסמכים**, או לבחור **שורות audit log כפי ש-Elasticsearch כותב אותן** או **Filebeat module או Elastic Agent (ECS)**.
- **לקרוא את ההיסטוריה של**: **רק מעכשיו והלאה**, או היום, 7 או 30 הימים האחרונים.
- **בדיקה**, ואז **חיבור**.

כל stream מציג אז את המצב שלו (**מעודכן**, **משלים פער**, **לא ניתן לקרוא**...) ואת ה-clusters שהאירועים שלהם נמצאים בו.
