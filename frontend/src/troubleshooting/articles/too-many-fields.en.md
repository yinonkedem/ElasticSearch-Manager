---
title: Too many fields
summary: An index refuses documents with new fields once it has index.mapping.total_fields.limit fields (1,000 by default).
category: data
order: 20
---
## How you see it

Writes fail with:

```
Limit of total fields [1000] has been exceeded
```

The **Data catalog** shows how many fields each index pattern has; the Advisor warns at 80% of the limit.

## Why

Dynamic mapping adds a field for every new key in the documents. Logs with free-form keys (headers, labels, JSON payloads) add fields without end. Every field also uses heap and slows searches.

## Fix it

1. **Map only what you search.** In the index template, `dynamic: false` keeps unmapped keys in `_source` (still returned, not searchable):

   ```
   PUT _index_template/my-logs
   {
     "index_patterns": ["my-logs-*"],
     "template": { "mappings": { "dynamic": false, "properties": { "@timestamp": { "type": "date" }, "message": { "type": "text" } } } }
   }
   ```

2. **Free-form keys in one field:** a `flattened` field holds any keys as one field.
3. **New indices only:** a mapping cannot be removed from an existing index. For a data stream, change the template, then roll over: `POST my-logs/_rollover`.

As a stopgap only (it moves the problem), raise the limit on the current index:

```
PUT my-logs-000007/_settings
{ "index.mapping.total_fields.limit": 2000 }
```
