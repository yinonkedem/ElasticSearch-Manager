import { expect, test } from '@playwright/test'

import { ADMIN, ADMIN_PASSWORD, signIn } from './accounts'

// Needs the dev portal and the developer bob (make seed-portal). Reads only: nothing is saved.

test('a team finds how to ask for Elasticsearch, and the tour walks through the form', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await signIn(page, 'bob', 'dev-portal-pass')
  await page.getByRole('button', { name: 'Help' }).click()
  await page.getByRole('menuitem', { name: 'All help' }).click()
  await expect(page.getByRole('heading', { name: 'For teams' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'For the DBA team' })).toHaveCount(0)
  await page.getByRole('link', { name: 'Ask for Elasticsearch' }).click()
  await expect(page.getByRole('heading', { name: 'The four steps' })).toBeVisible()

  await page.getByRole('button', { name: /Show me on the page/ }).first().click()
  await expect(page).toHaveURL(/\/requests\/new\?tour=request$/)
  const tour = page.locator('.ant-tour')
  for (const title of ['Four steps', 'What you need', "The project's short name", 'Your AD groups', 'Contacts', 'Next']) {
    await expect(tour.getByText(title, { exact: true })).toBeVisible()
    await tour.getByRole('button', { name: /^(Next|Finish)$/ }).click()
  }
  await expect(tour).toHaveCount(0)
  await expect(page).toHaveURL(/\/requests\/new$/) // finished: the address forgets the tour
})

test("the DBA team gets the page's own article from the help button", async ({ page }) => {
  await signIn(page, ADMIN, ADMIN_PASSWORD)
  await page.goto('/admin/automations')
  await page.getByRole('button', { name: 'Help' }).click()
  await page.getByRole('menuitem', { name: 'Help for this page' }).click()
  await expect(page).toHaveURL(/\/help\/admin-automations$/)
  await expect(page.getByRole('heading', { name: 'Automations', exact: true }).first()).toBeVisible()
  await page.goto('/help')
  await expect(page.getByRole('heading', { name: 'For the DBA team' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Seeing the clusters' })).toBeVisible()
})
