import { expect, type Page, test } from '@playwright/test'

// Needs the portal running with the dev cluster (https://localhost:9204, which holds orders-archive-*) registered.
async function signIn(page: Page) {
  await page.goto('/login')
  await page.getByLabel('Username').fill(process.env.ESM_E2E_USER ?? 'admin')
  await page.getByLabel('Password').fill(process.env.ESM_E2E_PASSWORD ?? 'admin-dev-password')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Fleet overview' })).toBeVisible()
}

test('create a project, let a rule claim an index pattern, then delete the project', async ({ page }) => {
  await signIn(page)
  await page.goto('/projects')
  await page.getByRole('button', { name: 'New project' }).click()
  const drawer = page.getByRole('dialog')
  await drawer.getByLabel('Short name').fill('e2e-team')
  await drawer.getByLabel('Name', { exact: true }).fill('E2E team')
  await drawer.getByRole('button', { name: 'Create' }).click()
  await page.getByRole('link', { name: 'E2E team' }).click()

  await expect(page.getByRole('heading', { name: 'E2E team' })).toBeVisible()
  await page.getByRole('tab', { name: /^Rules/ }).click()
  await page.getByPlaceholder('orders-*').fill('orders-archive-*')
  await page.getByRole('button', { name: 'Add rule' }).click()
  await expect(page.getByText('Rule orders-archive-* owns 1 index pattern(s)')).toBeVisible()
  await page.getByRole('tab', { name: /^Index patterns/ }).click()
  await expect(page.getByRole('link', { name: 'orders-archive-*' })).toBeVisible()

  await page.getByRole('button', { name: 'Delete' }).first().click()
  await page.getByRole('button', { name: 'OK' }).click()
  await expect(page).toHaveURL(/\/projects$/)
  await expect(page.getByRole('link', { name: 'E2E team' })).toBeHidden()
})
