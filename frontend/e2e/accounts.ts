import { expect, type Page } from '@playwright/test'

/**
 * The accounts the browser tests use. The tests read English, so they sign in with their own admin account (made
 * by global-setup.ts with the portal's first admin): a language or theme someone chose for the shared admin
 * account does not change what they see. ESM_E2E_USER and ESM_E2E_PASSWORD use an existing account instead.
 */
export const ADMIN = process.env.ESM_E2E_USER ?? 'e2e-admin'
export const ADMIN_PASSWORD = process.env.ESM_E2E_PASSWORD ?? 'e2e-admin-pass-1'
export const FIRST_ADMIN = {
  username: process.env.ESM_E2E_FIRST_ADMIN ?? 'admin',
  password: process.env.ESM_E2E_FIRST_ADMIN_PASSWORD ?? 'admin-dev-password',
}

export async function signIn(page: Page, username = ADMIN, password = ADMIN_PASSWORD) {
  await page.context().clearCookies()
  await page.goto('/login')
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).not.toHaveURL(/\/login/)
}
