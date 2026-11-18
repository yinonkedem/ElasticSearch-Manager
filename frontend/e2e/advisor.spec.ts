import { expect, type Page, test } from '@playwright/test'

// Needs the dev portal with the seeded dev stack collected (make seed, make seed-portal) and one advisor run
// (the worker runs it every 15 minutes; "Check now" on the page runs it at once). Nothing is changed.
const SHOTS = process.env.ESM_E2E_SHOTS

async function shot(page: Page, name: string) {
  if (!SHOTS) return
  await page.waitForTimeout(400)
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true })
}

async function signIn(page: Page, username: string, password: string) {
  await page.context().clearCookies()
  await page.goto('/login')
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).not.toHaveURL(/\/login/)
}

test('the advisor finds the seeded problems and says how to fix them', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await signIn(page, 'admin', 'admin-dev-password')
  await page.goto('/advisor')
  await page.getByRole('button', { name: 'Check now' }).click()
  await expect(page.getByText(/Checked: \d+ new/)).toBeVisible()

  for (const title of [
    'events-dynamic: 971 of 1,000 fields (97%)',
    'API key orders-sync never expires',
    'User dev-bob is a superuser',
    'broken-ilm-*: lifecycle error on 1 index(es)',
    /^Test is yellow/,
  ]) {
    await expect(page.getByText(title).first()).toBeVisible()
  }
  const row = page.getByRole('row', { name: /events-dynamic: 971 of 1,000 fields/ })
  await row.getByRole('button', { name: /expand/i }).click()
  await expect(page.getByText(/index.mapping.total_fields.limit/)).toBeVisible()
  await shot(page, 'advisor-findings')

  await page.getByRole('tab', { name: 'Rules' }).click()
  const rules = page.getByRole('tabpanel', { name: 'Rules' })
  await expect(rules.getByRole('cell', { name: 'Close to the field limit mapping.field_limit' })).toBeVisible()
  await shot(page, 'advisor-rules')
})

test('reports show capacity, usage by project and request turnaround', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await signIn(page, 'admin', 'admin-dev-password')
  await page.goto('/reports')
  await expect(page.getByRole('link', { name: 'Development' })).toBeVisible()
  await shot(page, 'reports-capacity')
  await page.getByRole('tab', { name: 'Usage by project' }).click()
  await expect(page.getByRole('link', { name: 'shipping' })).toBeVisible()
  await shot(page, 'reports-showback')
  await page.getByRole('tab', { name: 'Request turnaround' }).click()
  await expect(page.getByText('Sent → decision')).toBeVisible()
  await shot(page, 'reports-requests')
})
