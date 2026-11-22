---
title: Use what was set up for you
summary: The Guide tab of a set-up request: where to write, the keys, how to write in bulk, how to search, and how to ask for more.
audience: everyone
order: 40
---
When your request is set up, its **Guide** tab is your own instructions, made for your data. Every code block has a **Copy** button.

## Your setup

The names your applications use, one per dataset: a data stream such as `logs-orders.events-prod`, or an alias such as `orders-customers`. Always write to and search these names, never the indices behind them: the indices change when they roll over.

## Credentials

The API keys the DBA team made for you: one for the application that writes and, if you asked, one for an application that reads. The DBA team hands each key over through a safe channel; ES Manager never shows them again. Keep them in your secret store, never in code or in a ticket.

Send a name for your application with every request (the `X-Opaque-Id` header): the DBA team then sees which application sent what.

## Writing

- Write in bulk: a few thousand documents (about 5 to 15 MB) per `_bulk` request, not one by one.
- To a data stream, use the `create` action: data streams only add documents.
- When Elasticsearch answers 429 (too many requests), wait and send again, longer each time.
- Never add `refresh=true`: new documents become searchable within seconds anyway.

The guide shows a complete example for each dataset (**bulk.ndjson** and **Send it**).

## Searching

- Filter every search on a time range: Elasticsearch then skips whole indices.
- Use filters (`term`, `range`) for exact matches.
- Ask only for the fields you need, and keep `size` small.
- To read many results, use a point in time with `search_after`.

## Reading in Kibana

If you asked that your team reads in Kibana, sign in to Kibana with your AD account. To use Discover or dashboards you also need Kibana access: ask the DBA team if you do not have it.

## Need more?

For new fields, another dataset, longer retention or more keys, **Ask for a change** on the project's page: see [Change or retire a project](/help/change-or-retire).

> [!TIP]
> Below the guide, **More guides for the way you write your data** lists the DBA team's guides for your way of writing (Logstash, Beats...).
