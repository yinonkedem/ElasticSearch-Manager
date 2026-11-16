import { expect, type Page, test } from '@playwright/test'

// Needs the dev stack with demo data (make dev-up && make seed), the portal running, and the dev cluster
// (https://localhost:9204) registered, as the README describes.
async function signIn(page: Page) {
  await page.goto('/login')
  await page.getByLabel('Username').fill(process.env.ESM_E2E_USER ?? 'admin')
  await page.getByLabel('Password').fill(process.env.ESM_E2E_PASSWORD ?? 'admin-dev-password')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Fleet overview' })).toBeVisible()
}

test('an index pattern page shows its fields, limit, template and history', async ({ page }) => {
  await signIn(page)
  await page.goto('/catalog')
  await page.getByRole('link', { name: 'events-dynamic' }).click()

  await expect(page.getByRole('heading', { name: 'events-dynamic' })).toBeVisible()
  await expect(page.getByText(/of 1,000 fields used/)).toBeVisible() // the planted near-limit index
  await page.getByRole('tab', { name: /^History/ }).click()
  await expect(page.getByText('Version 1', { exact: true })).toBeVisible()
  await page.getByRole('tab', { name: 'Template' }).click()
  await expect(page.getByText(/No index template governs this pattern/)).toBeVisible()
})

test('field search leads to the field on its index pattern', async ({ page }) => {
  await signIn(page)
  await page.goto('/catalog?tab=fields')
  const search = page.getByPlaceholder('Field name, e.g. customer_id or user.id')
  await search.fill('department')
  await search.press('Enter')
  await page.getByRole('link', { name: 'user-profiles' }).click()

  await expect(page.getByRole('heading', { name: 'user-profiles' })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'department', exact: true })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'role', exact: true })).toBeHidden() // filtered to the field
})

test('an admin reads sample documents with a separate account', async ({ page }) => {
  // The viewer is on in the dev portal (ESM_SAMPLE_VIEWER=true); esm-sample may read every index.
  await signIn(page)
  await page.goto('/catalog')
  await page.getByRole('link', { name: 'user-profiles' }).click()
  await page.getByRole('tab', { name: 'Sample documents' }).click()
  await page.getByPlaceholder('your own user, or esm-sample').fill('esm-sample')
  await page.getByLabel('Password', { exact: true }).fill('esm-sample-pass')
  await page.getByRole('button', { name: 'Show documents' }).click()
  await expect(page.getByText(/document\(s\) of user-profiles in stored order/)).toBeVisible()
  await expect(page.getByText('"department"', { exact: false }).first()).toBeVisible()
})
