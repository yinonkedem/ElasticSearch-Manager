---
title: Snapshots שנכשלים
summary: מדיניות snapshot שהריצה האחרונה שלה נכשלה, או שלא הצליחה יותר מיום, משאירה את המידע האחרון בלי עותק.
category: data
order: 30
---
## לראות את זה

```
GET _slm/policy?filter_path=*.policy.repository,*.last_success,*.last_failure,*.next_execution
GET _slm/status
GET _cat/snapshots/my-repository?v&s=end_epoch:desc
```

‏`last_failure.details` אומר למה הריצה האחרונה נכשלה.

## לבדוק את ה-repository

```
POST _snapshot/my-repository/_verify
```

הבדיקה כותבת קובץ ניסיון מכל node: node שלא מצליח מופיע בתשובה.

## הסיבות הנפוצות

| מה כתוב | מה עושים |
|---|---|
| Node לא מצליח לכתוב, או `[…] is not shared` / ‏`location … doesn't match any of the locations specified by path.repo` | ב-shared file system, אותה תיקייה צריכה להיות mounted על **כל** node, ורשומה ב-`path.repo` ב-`elasticsearch.yml` של כל node |
| `AccessDeniedException` | התיקייה צריכה להיות שייכת למשתמש `elasticsearch` (אותו uid בכל שרת) |
| `No space left on device` | הדיסק של ה-repository מלא: נותנים ל-retention של SLM למחוק snapshots ישנים, או מוסיפים מקום |
| S3: ‏`Access Denied`, ‏`InvalidAccessKeyId` | המפתחות ב-keystore ‏(`s3.client.default.access_key`, ‏`secret_key`) שגויים: מתקנים אותם בכל node, ואז `POST _nodes/reload_secure_settings` |
| ‏`_slm/status` אומר `STOPPED` | ‏`POST _slm/start` |

## לצלם אחד עכשיו

אחרי התיקון:

```
POST _slm/policy/nightly/_execute
```

הדף מציע את זה עם **ביצוע** למדיניות שנכשלה.
