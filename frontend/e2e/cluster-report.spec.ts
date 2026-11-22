import { expect, test } from '@playwright/test'

import { ADMIN, ADMIN_PASSWORD, signIn } from './accounts'

// The dev cluster's report: built from what the portal collected, scanned now by the worker, and downloaded as
// one page. Nothing is changed (a scan only reads the cluster).
test('the report of a cluster: systems, a scan now, and the report as one page', async ({ page }) => {
  test.setTimeout(90_000)
  await page.setViewportSize({ width: 1440, height: 1000 })
  await signIn(page, ADMIN, ADMIN_PASSWORD)
  const fleet = (await (await page.request.get('/api/fleet')).json()) as { clusters: { id: number; name: string }[] }[]
  const dev = fleet.flatMap((env) => env.clusters).find((c) => c.name === 'Development')
  expect(dev).toBeDefined()
  await page.goto(`/clusters/${dev?.id}?tab=report`)

  // ES Manager's own data stream on the dev cluster: one pattern, its system the dataset's first word.
  const patterns = page.locator('[data-tour="report-patterns"]')
  await expect(page.getByText('Cluster health and disk')).toBeVisible()
  await expect(patterns.getByText('logs-shipping.events-dev', { exact: true })).toBeVisible()
  await patterns.getByText('logs-shipping.events-dev', { exact: true }).click()
  const drawer = page.getByRole('dialog')
  await expect(drawer.getByText('System shipping')).toBeVisible()
  await expect(drawer.getByText(/^\.ds-logs-shipping\.events-dev-/).first()).toBeVisible()
  await page.keyboard.press('Escape')

  // Scan now: the worker collects the cluster, and the report refreshes when it ends.
  await page.getByRole('button', { name: /Scan now/ }).click()
  await expect(page.getByText('Scan finished: the report shows the cluster as it is now.')).toBeVisible({ timeout: 60_000 })
  await expect(page.getByText(/Last scan .* by e2e-admin/)).toBeVisible()

  // The whole report as one page.
  const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('link', { name: /Download HTML/ }).click()])
  expect(download.suggestedFilename()).toMatch(/^index-report-dev-\d{8}-\d{4}\.html$/)
  const file = await download.path()
  const html = await (await import('node:fs/promises')).readFile(file, 'utf8')
  expect(html).toContain('<html lang="en" dir="ltr">')
  expect(html).toContain('logs-shipping.events-dev')
})
