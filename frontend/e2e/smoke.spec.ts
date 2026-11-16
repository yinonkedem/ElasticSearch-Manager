import { expect, test } from '@playwright/test'

const USERNAME = process.env.ESM_E2E_USER ?? 'admin'
const PASSWORD = process.env.ESM_E2E_PASSWORD ?? 'admin-dev-password'

test('sign in and reach the fleet without contacting any other server', async ({ page, baseURL }) => {
  // Air-gapped networks have no CDN, fonts or telemetry endpoints: every request must stay on our origin.
  const origin = new URL(baseURL ?? 'http://localhost:8080').origin
  const foreign: string[] = []
  page.on('request', (request) => {
    const url = new URL(request.url())
    if (url.protocol.startsWith('http') && url.origin !== origin) foreign.push(request.url())
  })

  await page.goto('/')
  await expect(page).toHaveURL(/\/login$/)

  await page.getByLabel('Username').fill(USERNAME)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()

  await expect(page.getByRole('heading', { name: 'Fleet overview' })).toBeVisible()
  // A portal lists the clusters of its environment; a new one shows how to add the first.
  await expect(page.getByText(/refreshes every 30 seconds|No clusters registered yet/)).toBeVisible()

  await page.getByRole('menuitem', { name: 'Admin' }).click()
  await page.getByRole('menuitem', { name: 'Users' }).click()
  await expect(page.getByRole('heading', { name: 'Users' })).toBeVisible()
  await expect(page.getByRole('cell', { name: /admin/ }).first()).toBeVisible()

  expect(foreign).toEqual([])
})
