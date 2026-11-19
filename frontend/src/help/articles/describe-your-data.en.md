---
title: Describe your data
summary: The Data step of a request: datasets, the example document, the fields and their use, how much data and for how long.
audience: everyone
order: 22
---
The **Data** step is where ES Manager learns what your documents look like and how many there are. Better answers make a better setup: fast searches, and no disk wasted.

## A dataset

A dataset is one kind of document. Each gets its own data stream (data that keeps coming in, by time) or its own index (data you change or delete by id).

- **Name**: lowercase letters, digits and `_`, for example `orders`. It is part of the index name.
- **What kind of data**: logs, metrics, traces, events, search, and so on. Much of the setup follows from it.
- **What it holds**: one sentence, for example "one document per order event of the checkout service".
- **Documents are changed or deleted by id later**: switch it on if you update documents. They then go to an index behind an alias, not to a data stream.
- **Time field**: the field that holds the time of the event, usually `@timestamp`.
- **New fields over time**: **Never: reject unknown fields**, **Sometimes: add them**, or **Often (free-form keys): keep, do not index**.

## The fields

1. Paste **One example document (JSON)**: a real-looking document, without real personal data.
2. Press **Fill in the fields from the example**. ES Manager reads the fields and suggests a type for each.
3. Check every field:
   - **Type**: `keyword` for ids, codes and names; `text` or `match_only_text` for text searched by its words; `long`, `integer` or `double` for numbers; `date`, `ip`, `geo_point`, `boolean`; `object` and `nested` hold the fields below them.
   - **Used for**: **filter, sort, aggregate**, **full-text search**, **both**, or **only shown**. A field that is only shown costs much less disk.
4. **Add a field** adds one; the minus sign removes one.

> [!TIP]
> Not sure about a type? Keep ES Manager's suggestion: the DBA team checks every field in the review.

## How much

- **Documents per day** (or **or GB per day**), and the **Busiest second (documents)**.
- Data that does not come in by time: **Documents in total** (or **or GB in total**).
- **Keep for (days)**: after that the data is deleted.
- **Searched often for (days)**: newer data stays on the fastest nodes. Switch on **Older data can move to cheaper nodes** when that is fine.
- **Growth in a year (%)**.
- **Average document (bytes)** is filled in from the example.

## How you write and search

- **Written by**: **Our application (an Elasticsearch client)**, **Logstash**, **Beats / Elastic Agent**, **Kafka Connect** or **Fluent Bit**. The DBA team's guides for that way of writing show next to it.
- **Searches per minute**, **Answers needed** (**In a second (people wait)** or **Later is fine (reports, jobs)**), and **Kinds of searches**.

## More than one kind of document

Press **Add a dataset** for each. Then **Next**: [who reads it, and sending it](/help/access-and-review).
