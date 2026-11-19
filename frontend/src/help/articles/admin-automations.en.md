---
title: Automations
summary: Changes made from a few fields, with a dry run first: the built-in ones, running one, the account, the script, the history, and making your own.
audience: admin
order: 260
---
**Admin → Automations** turns changes you make often into a form. For example: an AD group needs the same access as your read-only role, on other index patterns. You type the AD group and the patterns; ES Manager does the rest.

## Built in

| Automation | You fill in | It makes |
|---|---|---|
| **Access for an AD group, like an existing role** | The role to copy, the new role's name, the index patterns, the AD group | A copy of the role for the new patterns (every index privilege, and its cluster and Kibana privileges), and a role mapping that gives it to the group |
| **Read-only access for an AD group** | The role's name, the index patterns, the AD group | A role with `read` and `view_index_metadata` on the patterns, and its role mapping |
| **Snapshot repository on S3** | Name, bucket, S3 client, folder | The repository. Put the bucket's keys in every node's keystore first |
| **Lifecycle policy: roll over, then delete after some days** | Name, rollover size and age, days | The ILM policy |

## Run one

1. Open it (or **Run** in the list), choose the **Cluster**, and fill in the fields.
2. **Dry run**: with the portal's read-only account, each step says **create**, **update** (and what changes), **unchanged**, or **cannot check**.
3. **Apply…**: type an Elasticsearch account that may make the changes (for roles and role mappings: `manage_security`). The server uses it for this run only and never stores it. **Keep it in this tab for 30 minutes** saves typing it again. Steps already as wanted are skipped; a failed step stops the ones after it.
4. Or **Download script** for Kibana Dev Tools.

**Run history** shows every run: when, which automation, the cluster, who ran it, with which account, and the result. Every run is also in the portal audit log.

## Make your own

**New automation**:

- **Fields**: what the person running it fills in: text, a name, index patterns (a list), an AD group, a role on the cluster, a number, a choice from a list, or a secret (a password: sent to Elasticsearch and never kept or shown).
- **Steps**: Elasticsearch requests (`PUT`, `POST` or `GET`, a path and a JSON body), or **Copy a role for other index patterns**.
- Write `{{key}}` where a field goes, in the path or anywhere in the body. A list field written alone (`"{{patterns}}"`) becomes the list.

Values only fill in those places: they can never change the request around them. To change a built-in automation, **Copy to change** it.
