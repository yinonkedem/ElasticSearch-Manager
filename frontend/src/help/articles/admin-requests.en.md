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
4. ES Manager checks the cluster (at once after an apply; after a script, press **Check the cluster**, or with automatic collection it checks by itself every 5 minutes) and marks the request **set up**.

> [!WARNING]
> A conflict means an object with that name exists on the cluster and ES Manager does not manage it for this project. Rename or remove it (or change the request), then **Dry run** again.

## Change requests

A change request starts from what is set up now. **Request** shows **What changes** (fields added or retyped, retention, volumes, access), and the review and setup work as for a new request, with the DBA team's earlier choices kept. Its plan updates only what differs: the dry run shows **unchanged** for the rest, and a step adds the new fields to the data being written now. It makes API keys only when the team asks for **New API keys**. A field that changes its type in an index behind an alias is a conflict: it needs a reindex to a new index, which you do by hand.

## Retire requests

The team says why the project stops and what they want for its data. On **Review**, choose the cluster and **Approve**. The plan only ends the project's access: it invalidates the API keys ES Manager made for it, and removes its role mapping and roles (those ES Manager made). **Nothing is deleted from its data.** A retire request ends the access on one cluster: **Review** lists where ES Manager last saw the project's access, and a project with access on more than one cluster needs a retire request for each. The project shows **retired** when no cluster has its access.

To delete the data later, open the project's **Report**: **Delete script…** gives the Kibana Dev Tools requests that delete its data streams, indices, templates, policies, pipelines and access. Read it, take a snapshot if anyone may need the data, and run it yourself: ES Manager never deletes data.

## 3. The team's guide

Once approved, the team's **Guide** tab explains where to write, with which key, and how to search, for their data. Tag your own guides `logstash`, `beats`, `kafka`, `fluent_bit` or `application` to show them there too.
