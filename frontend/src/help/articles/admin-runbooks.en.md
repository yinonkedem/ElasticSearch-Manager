---
title: Runbooks and scripts from git
summary: Bring the DBA team's runbooks, scripts and templates from git, pick a topic and a platform, fill in your values once, and copy commands that are ready to run.
audience: admin
order: 255
---
**Runbooks** shows the DBA team's own procedures, scripts and templates (deploy a cluster, upgrade, Logstash, Filebeat), as they are in your git repository. Only admins see it.

## How a runbook is written in git

A runbook is a Markdown file that starts with a short header:

```yaml
---
topic: Filebeat          # runbooks with the same topic are grouped together
platform: vms            # vms or kubernetes
kind: runbook            # runbook (steps), explainer, reference, or troubleshooting
order: 6                 # place in the list (optional)
---

# Install Filebeat on the RHEL servers
```

- The title is the first `# ` heading.
- Without `platform`, the folder decides: `rhel-vms/` is VMs, `kubernetes/` is Kubernetes.
- Markdown without a `topic` (a README, for example) stays in git only.
- The files in the runbook's folder and its subfolders come with it: scripts (`.sh`, `.py`, `.ps1`), templates (`.yaml` with `${VARIABLES}`), the variables file (`env.example.sh`) and settings files. A folder called `archive` is left out.

Two runbooks with the same **topic** and different **platforms** (Filebeat on VMs, Filebeat on Kubernetes) show as one topic with a choice of platform.

**In Hebrew too:** the Hebrew version sits next to the runbook, with `.he` before the extension: `01-deploy.he.md` next to `01-deploy.md`. The portal shows them as one runbook with a choice of language. The Hebrew file needs only `topic:` in its header (the topic in Hebrew); its first heading is its title. Keep its code blocks exactly as in the English. `kind: troubleshooting` also lists the runbook on the **Troubleshooting** page.

## The runbooks that come with ES Manager

Each version of ES Manager carries a copy of the DBA team's runbooks repository: the runbooks and the scripts, templates and settings files in their folders, exactly what an import of a .zip would take.

- **A new portal starts with them.** The install puts them in a portal that has no runbooks yet.
- **After an upgrade of ES Manager**, **Runbooks** says when its copy brings new or updated runbooks and scripts: **Review and import** shows what would change, then **Apply**. Nothing changes by itself.
- **Import from git** offers the same copy as **Runbooks that come with ES Manager**, next to **A .zip from git**.
- A runbook you imported from a newer .zip is not offered back as an update. If you apply the copy anyway, the check shows it as changed first: import that .zip again afterwards.

## Import

The portals cannot reach git, so for runbooks newer than the copy in ES Manager you carry a .zip in:

1. On GitHub: **Code** → **Download ZIP** (or `git archive --format=zip -o runbooks.zip HEAD`).
2. Carry it into the environment.
3. **Runbooks** → **Import from git** → choose the .zip → **Check**.
4. The portal lists every runbook and file as **new**, **changed**, **removed** or **unchanged**, and the files it does not show (pictures, files over 512 KB). Nothing is kept yet.
5. **Apply**.

Do the same in each environment's portal. The next import of the same repository updates what changed and adds what is new. A changed runbook gets a new version (**Versions** shows the earlier ones), and a runbook that left the repository is kept as removed, never deleted.

## Read a runbook

- **Runbooks** shows one card per topic, with an option for each platform. **All platforms**, **On Kubernetes** and **On VMs** filter them; the search finds topics, titles and file names.
- A runbook opens with its steps on the side: tick each one as you finish it. Your browser remembers the ticks for that version.
- When the topic also has a runbook for another platform, the switch under the title opens it.
- A runbook written in Hebrew too has an **English / עברית** switch under the title. It opens in the language you chose last on a runbook (else the portal's), and the list shows titles and topics in it. Your values fill in the commands in either language.
- Links to other runbooks and to scripts open them in the portal. A link to a file that is not in the portal shows in italics.
- **Export** takes a runbook away as a **PDF** or one **Markdown (.md)** file: with your values or as in git, and with the scripts and files it uses in full at the end. For a PDF the print window opens: choose **Save as PDF** as the printer. The PDF starts with where the runbook comes from, which values its commands show, and who exported it when. Passwords are never in it.
- **Scripts and files** shows each runbook with the scripts it uses under it, in the order it names them, each with the line it says about itself. **All files** gives the plain list.

## Your values

The runbooks set their variables in the shell (`export HARBOR=harbor.example.local`), or in an `env.example.sh` next to them (`CLUSTER_NAME=es-prod`, and lists such as `ES_IPS=(10.0.0.11 10.0.0.12)`, filled in as values separated by spaces). Fill in the real values once, under **Your values**, and every command in every runbook shows them, highlighted and ready to copy. Open `env.example.sh` and **Download** it: you get `env.sh` with your values.

- The values belong to this portal, so each environment keeps its own (prod and test have different registries and clusters).
- A variable left empty stays as it is written in git.
- Passwords and keys (`..._PW`, `PASSWORD`, `TOKEN`) are never kept: type them in the shell.
- Values worked out on the server (`$(kubectl ...)`) are shown, not filled in.
- **Download env.sh** gives one file with every variable and your values: load it on the server with `. ./env.sh`.

## Scripts and templates

**Scripts and files** lists everything that came with the runbooks. A file's page shows:

- **What it does**: its opening comment or docstring.
- **Run it** (scripts): fields for its arguments, and the command with the variables it needs, ready to copy. The portal never runs scripts; you run them on the server, from a copy of the repository.
- Templates: **With your values** fills in the variables you have set; **Download** saves the file as shown, ready for `kubectl apply`.
- **Used in**: the runbooks that link to it.
