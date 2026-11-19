---
title: Review and set up requests
summary: From a team's request to a working setup: review, capacity fit, approve, dry run, apply or script, check, and the keys.
audience: admin
order: 230
---
A number next to **Requests** in the menu counts the requests waiting for you; **Requests** → **To review** lists them.

## 1. Review

1. Open the request and press **Start review**: the team sees **in review**.
2. **Request** shows what the team asked for. Ask questions in **Conversation**.
3. **Review** ranks this portal's clusters by how well the data fits: **Disk needed** against **Free below 85%**, and shards. Choose **Where to set it up**.
4. Check the recommended setup for each dataset, and change what you want: **Index mode**, **Primary shards**, **Replicas**, **Keep (days)**, **Hot (days)**, how unknown fields are treated, **API keys valid (days)**, **Template priority**.
5. Decide:
   - **Approve** (with **A note for the team (optional)**): the setup plan is made.
   - **Ask for changes**: say what to change; the request goes back to the team.
   - **Reject**: say why.

## 2. Set up

The **Setup** tab holds the plan: lifecycle policy, templates, pipeline, roles, role mappings, data stream or index, API keys.

1. **Dry run**: each step is compared with the cluster (create, update, unchanged, exists, or conflict), with the portal's read-only account.
2. Then either:
   - **Apply…**: type an Elasticsearch account that may manage templates, lifecycle, pipelines and security. The server uses it for this apply only and never stores it. **Keep it in this tab for 30 minutes** saves typing it again for the next applies on that cluster; reloading the page or signing out forgets it.
   - Or **Download script**: **For Kibana Dev Tools** or **As a bash script (curl)**, and run it yourselves.
3. New API keys show once: copy each, and hand it to the team through a safe channel (a password manager or secret store). ES Manager does not keep them.
4. ES Manager checks the cluster (**Check the cluster**, or by itself every 5 minutes after a script) and marks the request **set up**.

> [!WARNING]
> A conflict means an object with that name exists on the cluster and ES Manager does not manage it for this project. Rename or remove it (or change the request), then **Dry run** again.

## 3. The team's guide

Once approved, the team's **Guide** tab explains where to write, with which key, and how to search, for their data. Tag your own guides `logstash`, `beats`, `kafka`, `fluent_bit` or `application` to show them there too.
