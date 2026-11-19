---
title: When something is wrong
summary: A cluster that does not answer, certificate errors, a missing privilege, no charts, audit logs that cannot be read, AD sign-in.
audience: admin
order: 290
---
## A cluster shows an error

Open **Admin → Clusters** → **Edit** → **Test connection**. It names the problem:

- **Unreachable or timed out**: the network between the portal and the cluster (firewall, DNS, port 9200).
- **Certificate errors**: paste the right CA. For an older internal CA without the newer extensions, try **Relaxed**.
- **401**: the user name or password is wrong, or the API key was invalidated.
- **Not allowed**: **Features this account allows** lists the privilege missing; add it to the `esm_monitor` role.

The cluster's page also shows which collection failed, and why.

## The charts are empty

**Admin → Telemetry store** says whether history is being written (**Receiving history**) or failing (**Writing failed**, with the time). The store's cluster must be reachable, and its account must write `esm-*`.

## An audit stream cannot be read

The account needs the role `esm_audit_reader` on the cluster holding the stream; **Test** in **Admin → Audit logs** shows what the portal sees.

## AD sign-in fails

**Admin → Directory (AD)** → **Test** with the person's user name: each step says passed or failed. Common causes: the CA of the domain controllers, the service account's password, a base DN that does not hold the user. Local accounts still sign in.

## Notifications do not arrive

**Admin → Notifications** → **Send a test**. The webhook address or the mail server must be reachable from the portal.

## More

The portal's logs, backups, upgrades and limits are in OPERATIONS.md, in the bundle's `docs` folder.
