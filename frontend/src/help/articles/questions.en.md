---
title: Questions teams ask
summary: Short answers: a missing project, a request that waits, keys, errors when writing, a field with the wrong type.
audience: everyone
order: 90
---
## I do not see my project

You see the projects of the AD groups you are in, as they were when you signed in. Sign out and in again after joining a group. Still missing? Ask the DBA team to add your group, or you, to the project.

## My request has been waiting for a while

Look at its **Conversation**: the DBA team may have asked something. You can write there too, to ask where it stands.

## Where is my API key?

The DBA team gives it to you when the request is set up, through a safe channel. ES Manager shows a key once, to them, and does not keep it. Lost it? Ask for a new one: the old one is then invalidated.

## Elasticsearch answers 429 (Too Many Requests)

The cluster is busy. Wait a moment and send the same request again, waiting longer each time. Send fewer, bigger bulk requests rather than many small ones.

## A field has the wrong type

Once a field has a type, it stays with it in that index. Ask the DBA team: with a data stream the new type comes with the next index (a rollover); with an index and alias, the data is copied to a new index (a reindex). Your applications keep the same name either way.

## Documents are rejected: "strict" mapping

Your dataset accepts only the fields it was set up with (**New fields over time**: **Never**). To add fields, **Ask for a change** on the project's page: see [Change or retire a project](/help/change-or-retire).

## Who do I ask?

The DBA team, in the request's **Conversation**, or through your usual channel.
