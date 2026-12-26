---
topic: הורדות ממחשב Windows
---

# הורדות במחשב Windows עם גישה לאינטרנט

נכתב ב-2026-12-02.

כל קובץ שעובר את ה-air gap מורד במחשב ה-Windows, מועבר, ואז משמש בשרת ה-Linux. הדף הזה נותן את פקודות ה-PowerShell לשלב ההורדה של כל runbook. כל מה שאחרי ההעברה נשאר כפי שכתוב ב-runbooks.

| בשביל | הסעיף כאן | מחליף את |
| --- | --- | --- |
| ה-image של Logstash | [ה-image של Logstash](#ה-image-של-logstash) | 05 שלב 1.1 |
| images ו-chart חדשים לשדרוג | [images ו-chart לשדרוג](#images-ו-chart-לשדרוג) | 03 שלב 2.1, ו-05 "שדרוג Logstash מאוחר יותר" שלב 1 |
| קבצי מודל E5 | [קבצי מודל E5](#קבצי-מודל-e5) | 02 שלב 1 |
| nomic, דרך C בלבד | [nomic, דרך C](#nomic-דרך-c) | 02 שלב 8.1 |

כל סעיף מסתיים בכתיבת `SHA256SUMS.txt` ליד הקבצים. בשרת ה-Linux, פקודה אחת מוכיחה אחר כך שכל קובץ הגיע שלם.

## לפני שמתחילים (פעם אחת)

**1. Docker Desktop, עם Linux containers.** פותחים PowerShell ובודקים:

```powershell
docker info --format '{{.OSType}}'                  # must print: linux
docker version --format '{{.Server.Version}}'       # 28 or later
```

- אם מודפס `windows`, לוחצים בכפתור הימני על אייקון Docker בשורת המשימות ובוחרים **Switch to Linux containers**.
- אם הגרסה ישנה מ-28, ‏`docker save` לא מכיר את `--platform`. מעדכנים את Docker Desktop, או מוחקים את `--platform linux/amd64` משורות ה-`docker save` (ומשאירים אותו ב-`docker pull`).
- בחברות גדולות Docker Desktop דורש מנוי בתשלום; צוות ה-IT יודע אם יש לכם. גם Podman Desktop עובד: מקלידים `podman` במקום `docker`, ומשמיטים את `--platform linux/amd64` משורות ה-`save`.

**2. Helm**, רק לשדרוג (ה-chart של ה-operator): ‏`winget install Helm.Helm`, ואז פותחים חלון PowerShell חדש.

**3. מקום בדיסק.** כמה GB פנויים בכונן שמורידים אליו. הדוגמאות משתמשות ב-`C:\elastic-transfer`, עם תיקייה לכל אצווה.

## קובץ ה-checksum

מריצים את זה בתיקיית אצווה אחרי ההורדות שלה. זה כותב שורה לכל קובץ, `<sha256>  <file name>`, בפורמט שפקודת `sha256sum -c` של Linux קוראת.

```powershell
$lines = Get-ChildItem -File | Where-Object Name -ne 'SHA256SUMS.txt' | ForEach-Object {
  '{0}  {1}' -f (Get-FileHash -Algorithm SHA256 $_.FullName).Hash.ToLower(), $_.Name
}
[IO.File]::WriteAllText("$PWD\SHA256SUMS.txt", ($lines -join "`n") + "`n")
Get-Content SHA256SUMS.txt
```

כותבים אותו בדיוק עם השורות האלה. ‏`Out-File` ו-`Set-Content -Encoding UTF8` ב-Windows PowerShell שמים סימן בלתי נראה (BOM) בתחילת הקובץ. ‏`sha256sum` של Linux מדווח אז "no properly formatted checksum lines found".

## ה-image של Logstash

בשביל [05-logstash.md](05-logstash.md) שלב 1.1.

```powershell
$v   = "9.3.3"                                      # the version your Elasticsearch runs
$dir = "C:\elastic-transfer\logstash-$v"
New-Item -ItemType Directory -Force $dir | Out-Null
Set-Location $dir
docker pull --platform linux/amd64 "docker.elastic.co/logstash/logstash:$v"
docker save --platform linux/amd64 -o "logstash-$v.tar" "docker.elastic.co/logstash/logstash:$v"
Get-ChildItem                                        # logstash-9.3.3.tar
```

אחר כך מריצים את הבלוק של [קובץ ה-checksum](#קובץ-ה-checksum). מעבירים את התיקייה (ה-`.tar` ו-`SHA256SUMS.txt`) ל-`${IMAGES_DIR}` בשרת ה-Linux, למשל `/data/elastic-images-logstash`.

## images ו-chart לשדרוג

בשביל [03-upgrade.md](03-upgrade.md) שלב 2.1. שורות ה-Logstash הן בשביל [05-logstash.md](05-logstash.md) "שדרוג Logstash מאוחר יותר"; מדלגים עליהן אם אין לכם Logstash.

```powershell
$new = "9.5.7"                                      # NEW_VERSION in 03
$eck = "3.5.0"                                      # ECK_NEW in 03
$dir = "C:\elastic-transfer\upgrade-$new"
New-Item -ItemType Directory -Force $dir | Out-Null
Set-Location $dir

docker pull --platform linux/amd64 "docker.elastic.co/elasticsearch/elasticsearch:$new"
docker pull --platform linux/amd64 "docker.elastic.co/kibana/kibana:$new"
docker pull --platform linux/amd64 "docker.elastic.co/eck/eck-operator:$eck"
docker pull --platform linux/amd64 "docker.elastic.co/logstash/logstash:$new"

docker save --platform linux/amd64 -o "elasticsearch-$new.tar" "docker.elastic.co/elasticsearch/elasticsearch:$new"
docker save --platform linux/amd64 -o "kibana-$new.tar"        "docker.elastic.co/kibana/kibana:$new"
docker save --platform linux/amd64 -o "eck-operator-$eck.tar"  "docker.elastic.co/eck/eck-operator:$eck"
docker save --platform linux/amd64 -o "logstash-$new.tar"      "docker.elastic.co/logstash/logstash:$new"

helm repo add elastic https://helm.elastic.co
helm repo update
helm pull elastic/eck-operator --version $eck       # writes eck-operator-3.5.0.tgz
Get-ChildItem                                        # 4 .tar (3 without Logstash) + eck-operator-3.5.0.tgz
```

בלי Helm: פותחים בדפדפן את `https://helm.elastic.co/index.yaml`, מוצאים את השורה שמסתיימת ב-`eck-operator-3.5.0.tgz`, ומורידים את הכתובת הזו לתיקייה.

אחר כך מריצים את הבלוק של [קובץ ה-checksum](#קובץ-ה-checksum). מעבירים את התיקייה ל-`${IMAGES_DIR}` החדש והריק מ-03.

## קבצי מודל E5

בשביל [02-semantic-search-e5-nomic.md](02-semantic-search-e5-nomic.md) שלב 1. מקלידים `curl.exe`, לא `curl`: ב-Windows PowerShell, ‏`curl` היא פקודה אחרת.

```powershell
$dir = "C:\elastic-transfer\ml-models"
New-Item -ItemType Directory -Force $dir | Out-Null
Set-Location $dir
foreach ($m in "multilingual-e5-small", "multilingual-e5-small_linux-x86_64") {
  foreach ($ext in "metadata.json", "pt", "vocab.json") {
    curl.exe -fLO "https://ml-models.elastic.co/$m.$ext"
  }
}
Get-ChildItem                                        # 6 files
```

אחר כך מריצים את הבלוק של [קובץ ה-checksum](#קובץ-ה-checksum). מעבירים את התיקייה ל-`${MODELS_DIR}` בשרת ה-Linux; ‏`SHA256SUMS.txt` שם לא מזיק.

## nomic, דרך C

בשביל [02-semantic-search-e5-nomic.md](02-semantic-search-e5-nomic.md) שלב 8.1. משתמשים במספר גרסה קבוע של Ollama, לא ב-`latest`.

```powershell
$ov  = "0.x.y"                                      # pick a current Ollama release number
$dir = "C:\elastic-transfer\nomic"
New-Item -ItemType Directory -Force $dir | Out-Null
Set-Location $dir
docker pull --platform linux/amd64 "ollama/ollama:$ov"
docker run -d --name ollama-dl -v "${dir}\ollama:/root/.ollama" "ollama/ollama:$ov"
docker exec ollama-dl ollama pull nomic-embed-text
docker rm -f ollama-dl
docker save --platform linux/amd64 -o ollama.tar "ollama/ollama:$ov"
tar -czf nomic-ollama.tgz -C ollama models           # tar is built into Windows 10 and 11
Get-ChildItem                                        # ollama.tar, nomic-ollama.tgz, and the ollama folder
```

התיקייה `ollama` נשארת ב-Windows; התוכן שלה נמצא בתוך `nomic-ollama.tgz`. אחר כך מריצים את הבלוק של [קובץ ה-checksum](#קובץ-ה-checksum); הוא מכסה רק את הקבצים, לא את התיקייה. מעבירים את `ollama.tar`, ‏`nomic-ollama.tgz` ו-`SHA256SUMS.txt` ל-`/data/nomic` במחשב ה-Linux שלכם, וממשיכים עם 02 שלב 8.2.

## העברת הקבצים

- מעתיקים כל תיקייה כמו שהיא. לא פותחים ולא מחלצים את קבצי ה-`.tar` ב-Windows (חלק מכלי הארכיון מציעים לעשות את זה); שרת ה-Linux טוען אותם ארוזים.
- אפשר לשנות שם של קובץ, אבל משאירים את הסיומת `.tar`: ‏`push-images.sh` לוקח רק קבצי `.tar` ו-`.tar.gz`. שם ה-image נמצא בתוך הקובץ, לא בשם הקובץ.

## בשרת ה-Linux

בודקים כל קובץ לפני שמשתמשים בו, ואז ממשיכים עם ה-runbook:

```bash
(cd ${IMAGES_DIR} && sha256sum -c SHA256SUMS.txt)    # every line ends in: OK
bash scripts/push-images.sh
```

לקבצי E5 מריצים את אותה בדיקה ב-`${MODELS_DIR}`; ל-nomic, ב-`/data/nomic`.

## פתרון תקלות

| תסמין | סיבה סבירה | תיקון |
| --- | --- | --- |
| ‏`docker info` מדפיס `windows`, או ש-`docker pull` נכשל עם הודעה על מערכת ההפעלה | ‏Docker Desktop מריץ Windows containers | אייקון Docker בשורת המשימות ← **Switch to Linux containers** |
| ‏`docker save`: ‏"unknown flag: --platform" | Docker ישן מ-28 | מעדכנים את Docker Desktop, או מוחקים את `--platform linux/amd64` משורות ה-`save` |
| ‏`curl`: ‏"A parameter cannot be found that matches parameter name" | ‏`curl` בלי `.exe` ב-Windows PowerShell | מקלידים `curl.exe` |
| ‏`docker run` ‏(nomic): שגיאה על הכונן או על ה-volume | ל-Docker Desktop אין גישה לכונן הזה | Docker Desktop ← **Settings → Resources → File sharing**; או משתמשים בתיקייה מתחת לפרופיל המשתמש שלכם |
| ב-Linux, ‏`sha256sum`: ‏"no properly formatted checksum lines found" | ‏`SHA256SUMS.txt` נכתב עם BOM (למשל עם `Out-File`) | ב-Linux: ‏`sed -i '1s/^\xEF\xBB\xBF//' SHA256SUMS.txt`, ואז בודקים שוב |
| ב-Linux, שורה אומרת `FAILED` | הקובץ הזה השתנה או נקטע בדרך | מעתיקים את הקובץ הזה שוב; לא משתמשים בו עד שהבדיקה אומרת `OK` |
| ‏`push-images.sh`: ‏"has no image name:tag inside" | ה-image נשמר לפי ID במקום לפי שם | שומרים אותו שוב עם השם המלא, כמו בפקודות שלמעלה |

## מקורות

- [Docker: `docker image save`](https://docs.docker.com/reference/cli/docker/image/save/): ‏`--platform` דורש API 1.48 ומעלה
- [Elastic: Install ECK using the Helm chart](https://www.elastic.co/docs/deploy-manage/deploy/cloud-on-k8s/install-using-helm-chart): ה-repository ‏`https://helm.elastic.co`
