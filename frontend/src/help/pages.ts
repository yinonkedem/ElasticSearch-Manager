/**
 * The help article for each page of the portal, opened by the header's help button. Kept apart from the
 * articles themselves, so the first page loads without them.
 */

export function helpFor(pathname: string, isAdmin: boolean, seesEverything: boolean): string {
  const rules: [RegExp, string, string?][] = [
    // path, the article for teams and viewers, the article for admins
    [/^\/requests\/(new|\d+\/edit)/, 'ask-for-elasticsearch'],
    [/^\/requests\/\d+/, 'follow-your-request', 'admin-requests'],
    [/^\/requests/, 'follow-your-request', 'admin-requests'],
    [/^\/projects\/\d+/, 'your-projects', 'admin-projects'],
    [/^\/projects/, 'admin-projects'],
    [/^\/catalog\/families/, seesEverything ? 'data-catalog' : 'your-projects'],
    [/^\/catalog/, 'data-catalog'],
    [/^\/clusters/, 'fleet-and-clusters'],
    [/^\/activity/, 'activity'],
    [/^\/(advisor|reports)/, 'advisor-and-reports'],
    [/^\/guides/, 'guides', 'admin-guides'],
    [/^\/runbooks/, 'admin-runbooks'],
    [/^\/troubleshooting/, 'admin-troubleshooting-es'],
    [/^\/admin\/clusters/, 'admin-clusters'],
    [/^\/admin\/(environments|notifications)/, 'admin-new-portal'],
    [/^\/admin\/(telemetry|audit)/, 'admin-audit-logs'],
    [/^\/admin\/(users|directory)/, 'admin-users-and-ad'],
    [/^\/admin\/automations/, 'admin-automations'],
  ]
  for (const [pattern, slug, adminSlug] of rules) {
    if (pattern.test(pathname)) return isAdmin && adminSlug ? adminSlug : slug
  }
  return seesEverything ? 'fleet-and-clusters' : 'getting-started'
}
