# Building on Windows and installing without ingress or certificates

The simplest way to a first portal when:

- the computer with internet is **Windows with Docker Desktop**, and has no git: the code comes as a zip from
  GitHub;
- the environment has **no ingress controller**;
- you want to start **without certificates** (plain HTTP), and add them later.

`make bundle` does not run on Windows (it is a Linux script), so you build only the image there. The Helm chart
comes from the same zip. For everything else (the database, AD, troubleshooting) see
[INSTALL.md](../deploy/airgap/INSTALL.md).

In the examples the version is `2.5.1`: use the one you download.

## 1. Build the image on Windows

1. On GitHub, open the repository, **Tags → v2.5.1**, and download the **zip**. A tag gives you exactly that
   version.
2. Unzip it. In PowerShell, go into the unzipped folder: the one that holds `backend`, `frontend` and `deploy`.
3. In Docker Desktop, make sure it runs **Linux containers** (the default). Then:

   ```powershell
   docker build -f deploy/docker/Dockerfile --build-arg VERSION=2.5.1 -t esm:2.5.1 .
   docker save -o esm-2.5.1-amd64.tar esm:2.5.1
   ```

   The build downloads Python and npm packages, so this computer needs internet. A Windows PC is x86-64, the same
   as Tanzu, so the image fits as it is.

## 2. Carry two files in

| File | What for |
|---|---|
| `esm-2.5.1-amd64.tar` | The image |
| The source zip | The Helm chart (`deploy/helm/esm`) and the cluster roles (`deploy/es-setup`) |

The host you install from, inside, needs `docker` (logged in to your registry), `kubectl` and `helm`. If it has
no Helm, download the Linux amd64 Helm from get.helm.sh on the Windows computer and carry it in too.

## 3. The values file: no ingress, no certificates

Save as `prod.yaml` (one per environment: change the first three lines, see INSTALL.md section 4 for the
suggested names and colors):

```yaml
portal:
  environment: prod
  name: Production
  color: "#b42318"

image:
  registry: harbor.example.local/esm   # your registry project

ingress:
  enabled: false

api:
  service:
    type: LoadBalancer     # Tanzu with NSX / Avi gives it an address. No load balancer? NodePort

config:
  secureCookies: false     # needed over plain HTTP, or sign-in logs you out at once

postgresql:
  existingSecret: esm-postgres-app-user-db-secret   # host, port, database, username, password
  # no sslMode: no certificate needed for the database
```

The database and its Secret are described in INSTALL.md, [The database](../deploy/airgap/INSTALL.md#the-database-your-postgresql).

## 4. Install

```bash
docker load -i esm-2.5.1-amd64.tar
docker tag esm:2.5.1 harbor.example.local/esm/esm:2.5.1
docker push harbor.example.local/esm/esm:2.5.1

unzip <the zip> && cd <the unzipped folder>
helm upgrade --install esm ./deploy/helm/esm -n esm --create-namespace -f prod.yaml --wait --timeout 10m
```

The chart's version is the image tag, so the two match by themselves.

## 5. Open the portal and sign in

```bash
kubectl -n esm get svc esm-api
```

- **LoadBalancer:** browse to `http://<EXTERNAL-IP>`.
- **NodePort:** browse to `http://<any node's IP>:<port>`, the port after `80:` in the PORT(S) column.

The first admin's password:

```bash
kubectl -n esm get secret esm-app -o jsonpath='{.data.ESM_BOOTSTRAP_ADMIN_PASSWORD}' | base64 -d; echo
```

Sign in as `admin`, then continue with INSTALL.md,
[Connect this environment's clusters](../deploy/airgap/INSTALL.md#7-connect-this-environments-clusters).

> **Back up the Secret `esm-app`.** Its master key decrypts the cluster passwords stored in the database: a
> database backup is no use without it.

## Upgrading

Download the new version's zip, build and save the image as in step 1, carry it in, back up the database, and run
step 4 again with the same `prod.yaml`. The portal upgrades its tables by itself.

## Adding certificates later

Over plain HTTP, passwords cross the network unencrypted. When you have a certificate:

- **The portal:** put it behind HTTPS (an ingress with TLS, or your load balancer), then set
  `config.secureCookies: true`.
- **The database:** `postgresql.sslMode` and `postgresql.caSecret`, INSTALL.md, The database, step 3.

Run step 4 again after changing the values file.
