---
title: Ask for Elasticsearch
summary: A new request, step by step: your project, your data, who reads it, and sending it to the DBA team.
audience: everyone
order: 20
tour: request
---
Need Elasticsearch for a new project, or for new data? Ask in a request. You describe your data; ES Manager suggests the right setup for it (names, mapping, shards, lifecycle, keys); the DBA team reviews it and sets it up.

[Show me on the page](/requests/new?tour=request)

## Before you start

Have these at hand:

- [ ] A short name for the project (it becomes part of the index names)
- [ ] Your team's AD groups
- [ ] One example document of each kind of data (JSON), without real personal data
- [ ] About how much data: documents per day (or in total), and how long to keep it
- [ ] How you write the data (your application, Logstash, Beats, Kafka, Fluent Bit), and who reads it

## The four steps

Open **Requests** → **New request**. Every **Next** saves a draft, so you can stop and come back later: your drafts are in **Requests** → **Mine**.

### 1. Project and people

- **What you need, in a few words**: for example "Search for the orders service".
- **Project short name**: lowercase letters, digits and dashes, for example `orders`. It goes into your index, role and key names, so choose it with care.
- **Project name**, **Team / unit**, and **What the project does with Elasticsearch**.
- **How critical** and **Data classification**. Switch on **Holds personal data** when it does.
- **Needed by**: the date you need it.
- **The team's AD groups**: members of these groups join the project in ES Manager when they sign in.
- **Contacts**: the team lead, a technical contact, who is on call.

### 2. Data

One dataset for each kind of document, for example order events, and customers. [Describe your data](/help/describe-your-data) explains every field of this step.

### 3. Access

Who writes and who reads: API keys for your applications, your team in Kibana, and other AD groups that read. See [Who reads it, and sending it](/help/access-and-review).

### 4. Review and send

ES Manager shows what it would set up and what is still missing. When it says **Complete: you can send it to the DBA team.**, press **Send for review**.

> [!TIP]
> On every step, the **?** button at the top → **Show me around this page** points at that step's fields.

## What happens next

The DBA team reviews the request and answers in its **Conversation**. See [Follow your request](/help/follow-your-request).
