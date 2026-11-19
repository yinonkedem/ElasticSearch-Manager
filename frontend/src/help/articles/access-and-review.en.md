---
title: Who reads it, and sending it
summary: The Access and Review steps of a request: API keys, reading in Kibana, other readers, and sending it for review.
audience: everyone
order: 24
---
## Access

- **An API key for the application that writes**: on for most projects. Your application (or Logstash, Beats...) writes with this key.
- **An API key for an application that reads**: when an application searches the data.
- **People of the team read the data themselves (Kibana), with their AD accounts**: the members of your team's AD groups get read access, with their own accounts.
- **Other AD groups that read the data**: for example an analytics team. They get read access only.
- **Anything else the DBA team should know**: a deadline, special searches, questions.

> [!IMPORTANT]
> API keys are shown once, to the DBA team, when everything is set up. They hand them to you through a safe channel (a password manager or a secret store), never by email or in a ticket. ES Manager does not keep them.

## Review and send

The last step shows:

- **Still missing before you can send it**: what to fill in first. Each item says where.
- Or **Complete: you can send it to the DBA team.**
- What ES Manager would set up: for each dataset, the name your applications use, data stream or index with an alias, the index mode and the disk to plan. The DBA team may still change it.

Press **Send for review**. The request moves to **waiting for review**, and shows in the DBA team's list of requests to review.

## Saved as you go

**Save draft** saves without moving on; **Next** and **Back** save too. You can change a draft any time, from **Requests** → **Mine** → the request → **Edit**.
