import { expect, type Page, test } from '@playwright/test'

import { ADMIN, ADMIN_PASSWORD, signIn } from './accounts'

// Needs the dev portal with the dev stack's audit stream connected (Admin → Audit logs: es-dev's
// logs-elasticsearch.audit-*) and read at least once. Nothing is changed.
const SHOTS = process.env.ESM_E2E_SHOTS

async function shot(page: Page, name: string, fullPage = true) {
  if (!SHOTS) return
  await page.waitForTimeout(500) // let drawers finish sliding in
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage })
}


test('every change shows who made it, and the audit pages show who did what', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await signIn(page, ADMIN, ADMIN_PASSWORD)

  await page.goto('/admin/audit')
  await expect(page.getByRole('heading', { name: 'Audit logs' })).toBeVisible()
  await expect(page.getByText('up to date')).toBeVisible()
  await shot(page, 'audit-admin')

  // The shipping request's apply on es-dev (M5) made this role: the audit log says the elastic account did.
  await page.goto('/activity')
  const row = page.getByRole('row', { name: /Role shipping-writer created/ }).first()
  const author = row.getByRole('button', { name: /elastic/ })
  await expect(author).toBeVisible()
  await shot(page, 'activity-changes')

  await author.click()
  const drawer = page.getByRole('dialog')
  await expect(drawer.getByText('Where it was seen')).toBeVisible()
  await expect(drawer.getByText('What it did')).toBeVisible()
  await shot(page, 'activity-principal', false)
  await page.keyboard.press('Escape')

  await page.getByRole('tab', { name: 'Who did what' }).click()
  const who = page.getByRole('tabpanel', { name: 'Who did what' })
  await expect(who.getByRole('cell', { name: /elastic/ }).first()).toBeVisible({ timeout: 15_000 })
  await expect(who.getByText('Data used')).toBeVisible()
  await shot(page, 'activity-who')

  await page.getByRole('tab', { name: 'Audit events' }).click()
  const events = page.getByRole('tabpanel', { name: 'Audit events' })
  // The role was made when the dev stack was seeded: up to 30 days ago (its trial license lasts 30 days), and
  // other tests' role changes since then fill the first page: search for it.
  await events.getByText('Last 30d').click()
  await events.getByLabel('What').click()
  await page.getByTitle('Security changes (users, roles, API keys)').click()
  await events.getByPlaceholder('Search, e.g. an index or a user').fill('shipping-writer')
  await events.getByPlaceholder('Search, e.g. an index or a user').press('Enter')
  await expect(events.getByText(/elastic saved role shipping-writer/).first()).toBeVisible()
  await shot(page, 'activity-events')
})
