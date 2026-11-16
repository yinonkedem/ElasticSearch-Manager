import { expect, test } from '@playwright/test'

// Sign-in with the dev directory (make dev-up starts it, make seed-portal connects the portal to it).
test('AD accounts sign in with their groups, and accounts in no mapped group are refused', async ({ page, request }) => {
  const portal = await (await request.get('/api/portal')).json()
  test.skip(!portal.directory_sign_in, 'the portal has no directory configured (run make seed-portal)')

  await page.goto('/login')
  await expect(page.getByText('Use your organization (AD) account.')).toBeVisible()
  await page.getByLabel('Username').fill('dana')
  await page.getByLabel('Password').fill('dana-ad-pass')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'My projects' })).toBeVisible()
  await expect(page.getByText('Payments API')).toBeVisible()

  await page.context().clearCookies()
  await page.goto('/login')
  await page.getByLabel('Username').fill('gal')
  await page.getByLabel('Password').fill('gal-ad-pass')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByText(/not in an AD group that may use ES Manager/)).toBeVisible()
})
