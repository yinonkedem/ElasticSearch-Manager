---
title: The data catalog
summary: Every index pattern of every cluster: filters, field search, and an index pattern's fields, template, history, indices, growth and disk usage.
audience: viewer
order: 120
---
**Data catalog** groups every index of every cluster into index patterns (a data stream, a rollover alias, the indices of one template, or daily indices with the same name).

## Index patterns

Filter by **Environment**, **Cluster**, **Structure** (data stream, alias, standalone...), **Index mode** (standard, logsdb, time_series, lookup), **Content** (logs, metrics, search...), **Owner** (a project, or **No owner**), and **Name contains…**. **System** shows Elasticsearch's own indices too.

Marks on a line:

- **near the field limit**: the mapping is close to its limit of fields.
- **conflicts**: a field has different types in different indices.
- **dynamic**: fields the template does not define, added by the documents themselves.

## Field search

**Field search** finds a field in every index of every cluster: for example `customer_id`, with its type in each place. **Exact name** finds only that name. A field with different types in different places is marked.

## An index pattern's page

- **Fields**: every field, its type, and where it comes from (the template, a dynamic template, or added by a document).
- **Template**: the template that makes the indices, and the fields documents added beyond it (drift).
- **History**: every mapping version, field by field: what was added, removed or changed type, and when.
- **Indices**: the indices behind the pattern.
- **Growth**: size, documents and indexing over time.
- **Disk usage**: per field, on request (it needs the role `esm_disk_usage` on the cluster).
- **Sample documents**: a few real documents, for admins only, when the DBA team turned the viewer on.

Admins can also give the pattern an owner: **Change owner…**.
