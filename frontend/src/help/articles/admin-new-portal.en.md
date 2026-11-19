---
title: Set up a new environment's portal
summary: From the first sign-in to a working portal: environments, clusters, the telemetry store, audit logs, AD, notifications, projects and guides.
audience: admin
order: 210
---
Every environment (dev, test, prod...) has its own portal on its own Tanzu, which sees only its own clusters. Installing it is in INSTALL.md, in the bundle's `docs` folder. Then, in the portal:

## The checklist

- [ ] **Sign in as the first admin.** Its password is in the `esm-app` Secret (`ESM_BOOTSTRAP_ADMIN_PASSWORD`). Keep this local account: it is the way in when AD is down.
- [ ] **Admin → Environments**: the stages your clusters belong to, in the order the fleet shows them.
- [ ] **Prepare the clusters**: create the read-only role `esm_monitor` and the user `esm-monitor` on each cluster, from the bundle's `es-setup` folder.
- [ ] **Admin → Clusters → Add cluster** for each cluster. See [Clusters](/help/admin-clusters).
- [ ] **Admin → Telemetry store**: the cluster that keeps the history behind the charts and the audit-log results. Press **Test, prepare and save**.
- [ ] **Admin → Audit logs**: who did what. See [Connect the audit logs](/help/admin-audit-logs).
- [ ] **Admin → Directory (AD)**: sign-in with AD accounts, and which AD groups give which role. See [Users and AD sign-in](/help/admin-users-and-ad).
- [ ] **Admin → Notifications**: a webhook (Mattermost, Slack, Rocket.Chat…) and/or email for new advisor findings, and the language of the messages. **Send a test**.
- [ ] **Projects**: one project for each team, with its AD groups. See [Projects, owners and AD groups](/help/admin-projects).
- [ ] **Guides**: import your guides and runbooks, or the export of another environment's portal. See [Write guides and runbooks](/help/admin-guides).

## The portal's name and color

The banner at the top (for example **Production**, in red) comes from the Helm values `portal.name`, `portal.environment` and `portal.color`, so people always know which environment they are in.

> [!TIP]
> The first collection of a new cluster starts within a minute. The fleet, the catalog and the advisor fill in by themselves from there.
