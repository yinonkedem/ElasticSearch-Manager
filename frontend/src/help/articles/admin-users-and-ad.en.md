---
title: Users and AD sign-in
summary: Portal roles, local accounts, and signing in with Active Directory over LDAPS, with AD groups giving roles.
audience: admin
order: 280
---
## Roles

| Role | Sees | Does |
|---|---|---|
| **admin** (the DBA team) | Everything, the runbooks included | Registers clusters, sets up requests, owns data, writes guides, runs automations, configures the portal |
| **viewer** | Everything except runbooks and automations | Looks |
| **developer** | Their projects, their index patterns, their requests, the guides | Asks for Elasticsearch |

## Local accounts

**Admin → Users**: **Add user** (**Username**, **Display name**, **Email**, **Roles**, **Password**), **Edit**, **Reset password** (the user is signed out), **Disable** and **Enable**. Keep at least one local admin: local accounts always win their name over AD, so it is the way in when AD is down.

## Sign in with AD

**Admin → Directory (AD)**:

1. **LDAPS addresses**: two or more domain controllers (`ldaps://...:636`), tried in order.
2. **Service account**: a read-only account that may search users and groups, and its **Password**.
3. **Search users under**: the base DN, for example `DC=example,DC=local`.
4. **CA certificate (PEM)** and **Certificate checking**, as for clusters.
5. **Users and groups**: the AD defaults usually fit (**User filter**, attributes, nested groups).
6. **Portal roles from AD groups**: **Add group** for each group, with its role. The DBA team's group gets **admin**.
7. **Test** with a **User name (optional)** (and **Their password (optional)**): each step says passed or failed, then which roles and projects that person would get.
8. Switch on **Sign-in with AD**, and **Save**.

Projects take their members from their AD groups at every sign-in. See [Projects, owners and AD groups](/help/admin-projects).
