---
title: Change or retire a project
summary: Ask for more fields, longer retention, new datasets or new keys; or tell the DBA team a project is no longer needed.
audience: everyone
order: 35
---
Anyone in a project can ask for a change, or ask to retire it, from the project's page (**My projects** → the project).

## Ask for a change

1. Press **Ask for a change**. A request opens with what is set up now: the same project, datasets, fields, volumes and access.
2. Change what you need:
   - New fields in a dataset: add them in **Data** (or paste a new example document and press **Fill in the fields from the example**).
   - Longer or shorter retention: **Keep for (days)**.
   - More data: **Documents per day**, **Busiest second (documents)**.
   - A new kind of document: **Add a dataset**.
   - Readers: **Other AD groups that read the data**, Kibana.
   - **New API keys**: new keys for your applications. The keys you have stay valid until they expire or the DBA team invalidates them.
3. The last step shows **What changes**. Press **Send for review**.

Some things stay as they are: the project's short name, and the names of datasets already set up (they are part of the index names). A change cannot remove a dataset: to stop one, ask the DBA team.

> [!NOTE]
> New fields reach the data you write right away. A field that changes its type gets the new type from the next index (a rollover); in an index behind an alias, the DBA team copies the data to a new index (a reindex).

## Retire a project

When a project is no longer needed:

1. Press **Retire the project…**, then **Open a retire request**.
2. Write **Why the project stops**, and **What the team wants for the data** (for example: keep it until the end of the year).
3. **Send for review**.

When the DBA team sets it up, the project's API keys stop working, and its roles and role mappings are removed. **The data stays**: its indices, templates and policies are not touched. Only the DBA team deletes data, when they decide to. The project shows **retired**. A project on more than one cluster needs a retire request for each: the DBA team tells you.

## The report

**Report**, on the project's page, lists everything the project has on Elasticsearch: see [Your projects and your data](/help/your-projects).
