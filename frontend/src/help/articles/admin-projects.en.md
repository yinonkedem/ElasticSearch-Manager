---
title: Projects, owners and AD groups
summary: Create projects for the teams, give them AD groups and members, and decide which index patterns each owns.
audience: admin
order: 240
---
A project is a team's use of Elasticsearch. It owns index patterns, has people, and its members see it under **My projects**.

## Create a project

**Projects** → **New project**: **Short name**, **Name**, **Team / unit**, **Criticality**, **Data classification**, **What it is for**, contacts, **Other names** (other names the team's indices and roles use), and **AD groups**. Approving a request creates its project by itself.

## People

- Members of the project's **AD groups** join it when they sign in, and leave it when they leave the group.
- **Add a user…** adds someone by hand, as **owner** or **member**.

## Which data belongs to the project

ES Manager decides the owner of every index pattern, in this order:

1. An admin's choice: **Change owner…** on the index pattern's page.
2. `_meta` in the data: a `project` (or `team`) key in the mapping, the data stream or the template. Everything ES Manager sets up carries it.
3. The project's **Rules**: a pattern such as `orders-*`, optionally on one cluster, with a **Priority** (**Higher wins**). Or a **System**, such as `orders`: every index whose first word is `orders` (`orders-events-2026.11.01`, `orders_api`, `logs-orders.events-prod`), by the naming rule of [the cluster report](/help/cluster-report), where **Link…** adds one in a click.

## Unowned index patterns

**Projects** → **Unowned index patterns** lists data nobody owns, with **Probably owned by** (from role names, users, keys and names). **Assign** gives it to a project, or add a rule to the project.

> [!TIP]
> Data without an owner has nobody to ask before deleting it, and nobody to warn when it grows. Keep this list empty.
