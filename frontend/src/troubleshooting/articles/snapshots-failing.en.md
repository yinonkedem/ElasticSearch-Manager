---
title: Snapshots failing
summary: A snapshot policy whose last run failed, or that has not succeeded for more than a day, leaves recent data without a copy.
category: data
order: 30
---
## See it

```
GET _slm/policy?filter_path=*.policy.repository,*.last_success,*.last_failure,*.next_execution
GET _slm/status
GET _cat/snapshots/my-repository?v&s=end_epoch:desc
```

`last_failure.details` says why the last run failed.

## Check the repository

```
POST _snapshot/my-repository/_verify
```

It writes a test file from every node: a node that cannot is named in the answer.

## The usual causes

| What it says | What to do |
|---|---|
| A node cannot write, or `[…] is not shared` / `location … doesn't match any of the locations specified by path.repo` | On a shared file system, the same folder must be mounted on **every** node, and listed in `path.repo` in each node's `elasticsearch.yml` |
| `AccessDeniedException` | The folder must belong to the `elasticsearch` user (the same uid on every server) |
| `No space left on device` | The repository's disk is full: let the SLM retention delete old snapshots, or add space |
| S3: `Access Denied`, `InvalidAccessKeyId` | The keys in the keystore (`s3.client.default.access_key`, `secret_key`) are wrong: fix them on every node, then `POST _nodes/reload_secure_settings` |
| `_slm/status` says `STOPPED` | `POST _slm/start` |

## Take one now

Once it is fixed:

```
POST _slm/policy/nightly/_execute
```

The page offers this with **Apply** for the policy that failed.
