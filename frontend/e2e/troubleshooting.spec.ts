import { expect, test } from '@playwright/test'

import { ADMIN, ADMIN_PASSWORD, signIn } from './accounts'

// Needs the dev portal with the seeded dev stack collected (make seed, make seed-portal). Nothing is changed:
// the fix is only dry-run.
test('troubleshooting finds the seeded problems and opens a fix filled in', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await signIn(page, ADMIN, ADMIN_PASSWORD)
  await page.goto('/')
  await page.getByRole('menuitem', { name: 'Troubleshooting' }).click()
  await expect(page.getByRole('heading', { name: 'Troubleshooting' })).toBeVisible()
  const found = page.getByRole('alert').filter({ hasText: 'Found now in the last scans' })
  await expect(found.getByRole('link', { name: 'Lifecycle (ILM) errors' })).toBeVisible()

  await found.getByRole('link', { name: 'Lifecycle (ILM) errors' }).click()
  await expect(page.getByText('broken-ilm-*: lifecycle error on 1 index(es)')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Retry the step' })).toBeVisible()
  const card = page.locator('.ant-card').filter({ hasText: 'broken-ilm-*: lifecycle error on 1 index(es)' }).last()
  await card.getByRole('button', { name: /Apply: Retry the failed lifecycle step/ }).click()

  await expect(page.getByRole('heading', { name: 'Retry the failed lifecycle step' })).toBeVisible()
  await expect(page.getByText(/^broken-ilm-/).first()).toBeVisible() // the index is filled in
  await page.getByRole('button', { name: /Dry run/ }).click()
  await expect(page.getByText(/_ilm\/retry/).first()).toBeVisible()
})
