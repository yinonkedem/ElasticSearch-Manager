---
topic: Downloads from Windows
platform: kubernetes
kind: reference
order: 6
---

# Downloads on a Windows computer with internet access

Written 2026-12-02.

Every file that crosses the air gap is downloaded on the Windows computer, carried across, then used on the Linux server. This page gives the PowerShell commands for each runbook's download step. Everything after the transfer stays as written in the runbooks.

| For | Section here | Replaces |
| --- | --- | --- |
| Logstash image | [Logstash image](#logstash-image) | 05 Step 1.1 |
| New images and chart for an upgrade | [Upgrade images and chart](#upgrade-images-and-chart) | 03 Step 2.1, and 05 "Upgrading Logstash later" step 1 |
| E5 model files | [E5 model files](#e5-model-files) | 02 Step 1 |
| nomic, Way C only | [nomic, Way C](#nomic-way-c) | 02 Step 8.1 |

Each section ends by writing `SHA256SUMS.txt` next to the files. On the Linux server, one command then proves that every file arrived whole.

## Before you start (once)

**1. Docker Desktop, with Linux containers.** Open PowerShell and check:

```powershell
docker info --format '{{.OSType}}'                  # must print: linux
docker version --format '{{.Server.Version}}'       # 28 or later
```

- If it prints `windows`, right-click the Docker icon in the taskbar and choose **Switch to Linux containers**.
- If the version is older than 28, `docker save` does not know `--platform`. Update Docker Desktop, or delete `--platform linux/amd64` from the `docker save` lines (keep it on `docker pull`).
- Docker Desktop needs a paid subscription in larger companies; your IT team knows whether you have one. Podman Desktop also works: type `podman` instead of `docker`, and leave `--platform linux/amd64` out of the `save` lines.

**2. Helm**, only for an upgrade (the operator chart): `winget install Helm.Helm`, then open a new PowerShell window.

**3. Disk space.** Several GB free on the drive you download to. The examples use `C:\elastic-transfer`, with one folder per batch.

## The checksum file

Run this in a batch folder after its downloads. It writes one line per file, `<sha256>  <file name>`, in the format the Linux `sha256sum -c` command reads.

```powershell
$lines = Get-ChildItem -File | Where-Object Name -ne 'SHA256SUMS.txt' | ForEach-Object {
  '{0}  {1}' -f (Get-FileHash -Algorithm SHA256 $_.FullName).Hash.ToLower(), $_.Name
}
[IO.File]::WriteAllText("$PWD\SHA256SUMS.txt", ($lines -join "`n") + "`n")
Get-Content SHA256SUMS.txt
```

Write it with exactly these lines. `Out-File` and `Set-Content -Encoding UTF8` in Windows PowerShell put an invisible marker (a BOM) at the start of the file. The Linux `sha256sum` then reports "no properly formatted checksum lines found".

## Logstash image

For [05-logstash.md](05-logstash.md) Step 1.1.

```powershell
$v   = "9.3.3"                                      # the version your Elasticsearch runs
$dir = "C:\elastic-transfer\logstash-$v"
New-Item -ItemType Directory -Force $dir | Out-Null
Set-Location $dir
docker pull --platform linux/amd64 "docker.elastic.co/logstash/logstash:$v"
docker save --platform linux/amd64 -o "logstash-$v.tar" "docker.elastic.co/logstash/logstash:$v"
Get-ChildItem                                        # logstash-9.3.3.tar
```

Then run [the checksum file](#the-checksum-file) block. Carry the folder (the `.tar` and `SHA256SUMS.txt`) to `${IMAGES_DIR}` on the Linux server, for example `/data/elastic-images-logstash`.

## Upgrade images and chart

For [03-upgrade.md](03-upgrade.md) Step 2.1. The Logstash lines are for [05-logstash.md](05-logstash.md) "Upgrading Logstash later"; skip them if you have no Logstash.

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

Without Helm: open `https://helm.elastic.co/index.yaml` in the browser, find the line that ends in `eck-operator-3.5.0.tgz`, and download that address into the folder.

Then run [the checksum file](#the-checksum-file) block. Carry the folder to the new, empty `${IMAGES_DIR}` from 03.

## E5 model files

For [02-semantic-search-e5-nomic.md](02-semantic-search-e5-nomic.md) Step 1. Type `curl.exe`, not `curl`: in Windows PowerShell, `curl` is a different command.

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

Then run [the checksum file](#the-checksum-file) block. Carry the folder to `${MODELS_DIR}` on the Linux server; `SHA256SUMS.txt` there does no harm.

## nomic, Way C

For [02-semantic-search-e5-nomic.md](02-semantic-search-e5-nomic.md) Step 8.1. Use a fixed Ollama version number, not `latest`.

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

The `ollama` folder stays on Windows; its content is inside `nomic-ollama.tgz`. Then run [the checksum file](#the-checksum-file) block; it covers only the files, not the folder. Carry `ollama.tar`, `nomic-ollama.tgz` and `SHA256SUMS.txt` to `/data/nomic` on your Linux computer, and continue with 02 Step 8.2.

## Carry the files across

- Copy each folder as it is. Do not open or unpack the `.tar` files on Windows (some archive tools offer to); the Linux server loads them packed.
- You may rename a file, but keep its `.tar` ending: `push-images.sh` only picks up `.tar` and `.tar.gz` files. The image name is inside the file, not in the file name.

## On the Linux server

Check every file before you use it, then continue with the runbook:

```bash
(cd ${IMAGES_DIR} && sha256sum -c SHA256SUMS.txt)    # every line ends in: OK
bash scripts/push-images.sh
```

For the E5 files, run the same check in `${MODELS_DIR}`; for nomic, in `/data/nomic`.

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `docker info` prints `windows`, or `docker pull` fails with a message about the operating system | Docker Desktop runs Windows containers | Docker icon in the taskbar → **Switch to Linux containers** |
| `docker save`: "unknown flag: --platform" | Docker older than 28 | Update Docker Desktop, or delete `--platform linux/amd64` from the `save` lines |
| `curl`: "A parameter cannot be found that matches parameter name" | `curl` without `.exe` in Windows PowerShell | Type `curl.exe` |
| `docker run` (nomic): error about the drive or the volume | Docker Desktop has no access to that drive | Docker Desktop → **Settings → Resources → File sharing**; or use a folder under your user profile |
| On Linux, `sha256sum`: "no properly formatted checksum lines found" | `SHA256SUMS.txt` was written with a BOM (for example with `Out-File`) | On Linux: `sed -i '1s/^\xEF\xBB\xBF//' SHA256SUMS.txt`, then check again |
| On Linux, a line says `FAILED` | That file changed or was cut short on the way | Copy that file again; do not use it until the check says `OK` |
| `push-images.sh`: "has no image name:tag inside" | The image was saved by ID instead of by name | Save it again with the full name, as in the commands above |

## Sources

- [Docker: `docker image save`](https://docs.docker.com/reference/cli/docker/image/save/): `--platform` needs API 1.48 or later
- [Elastic: Install ECK using the Helm chart](https://www.elastic.co/docs/deploy-manage/deploy/cloud-on-k8s/install-using-helm-chart): the `https://helm.elastic.co` repository
