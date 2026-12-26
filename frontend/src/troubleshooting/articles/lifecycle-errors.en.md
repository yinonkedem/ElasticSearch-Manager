---
title: Lifecycle (ILM) errors
summary: An index in a lifecycle error stays where it is (no rollover, no deletion) until the cause is fixed and the step is retried.
category: data
order: 10
---
## See which indices and why

```
GET */_ilm/explain?only_errors=true&filter_path=indices.*.policy,indices.*.step,indices.*.failed_step,indices.*.step_info
GET .ds-*/_ilm/explain?only_errors=true&filter_path=indices.*.policy,indices.*.failed_step,indices.*.step_info
GET _ilm/status
```

The second one is for data streams, whose indices are hidden. `step_info` says what failed.

## The usual causes

| The error | What to do |
|---|---|
| `index.lifecycle.rollover_alias [x] does not point to index [y]`, or `setting [index.lifecycle.rollover_alias] for index [y] is empty or not defined` | The index has no write alias. Give it one: `POST _aliases { "actions": [ { "add": { "index": "y", "alias": "x", "is_write_index": true } } ] }`, or set `index.lifecycle.rollover_alias`. Data streams need neither |
| `policy [x] does not exist` | Create the policy, or point the index at an existing one: `PUT y/_settings { "index.lifecycle.name": "x" }` |
| A shrink or allocate step that cannot find a node | The policy wants nodes or attributes that are not there: change the policy |
| `_ilm/status` says `STOPPED` | Someone stopped ILM: `POST _ilm/start` |

## Retry the step

Once the cause is fixed:

```
POST my-index-000001/_ilm/retry
```

The page offers this with **Apply** for the indices it found in error.
