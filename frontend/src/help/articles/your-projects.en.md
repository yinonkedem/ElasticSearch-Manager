---
title: Your projects and your data
summary: My projects, a project's page, and an index pattern's page: fields, history, size, keys and people.
audience: everyone
order: 50
---
**My projects** is your start page: one card for each project of your team, with its index patterns, indices, documents, size, and how much is written and searched.

## A project

Open a project to see (on its page, **?** → **Show me around this page** points at each part):

- At the top: its short name, how critical it is, its data classification, its team, contacts and AD groups.
- **Index patterns**: your data. Each line is one index pattern (for example `logs-orders.events-*`) on one cluster, with its size and why it belongs to the project.
- **Growth**: how the project's data grows over time.
- **Credentials**: the roles, users and API keys of the project, with **Expires**. API keys without an expiry stay valid until someone invalidates them.
- **People**: who is in the project, and whether they came from an AD group or were added by an admin.
- **Activity**: what changed in the project's data, and who did it.

## An index pattern

Open an index pattern (from **Index patterns**) to see everything about that data:

- **Fields**: every field with its type. When a field has different types in different indices, ES Manager says so: searches and Kibana cannot treat it as one field.
- **Template**: the index template that makes new indices, and the fields documents added by themselves.
- **History**: every version of the mapping, field by field.
- **Indices**: the indices behind the pattern, their size, shards and lifecycle.
- **Growth**: size and documents over time.

> [!NOTE]
> ES Manager reads only the description of your data (names, fields, sizes), never the documents themselves.
