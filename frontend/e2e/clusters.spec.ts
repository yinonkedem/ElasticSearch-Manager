import { readFileSync } from 'node:fs'

import { expect, type Page, test } from '@playwright/test'

import { ADMIN, ADMIN_PASSWORD } from './accounts'

// Needs the dev stack (make dev-up && make seed), `make api` and `esm worker` running.
// Registers the dev "prod-b" cluster (Elasticsearch 8.19, reachable from this machine on port 9202) under a
// temporary name, waits until the worker collected it, then removes it again.
const CA_PEM = readFileSync(new URL('../../deploy/compose/.dev/certs/ca/ca.crt', import.meta.url), 'utf8')
const NAME = 'E2E Prod B'

async function signIn(page: Page) {
  await page.goto('/login')
  await page.getByLabel('Username').fill(ADMIN)
  await page.getByLabel('Password').fill(ADMIN_PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('heading', { name: 'Fleet overview' })).toBeVisible()
}

type Admin = { id: number; name: string }

/** A cluster an earlier run left behind (it stopped before removing it) would block adding it again. */
async function removeLeftover(page: Page, csrf: string) {
  const clusters = (await (await page.request.get('/api/admin/clusters')).json()) as Admin[]
  for (const cluster of clusters.filter((c) => c.name === NAME)) {
    await page.request.delete(`/api/admin/clusters/${cluster.id}`, { headers: { 'X-CSRF-Token': csrf } })
  }
}

test('add a cluster with a connection test, see it collected, then remove it', async ({ page }) => {
  test.setTimeout(120_000)
  await signIn(page)
  const csrf = (await (await page.request.get('/api/auth/me')).json()) as { csrf_token: string }
  await removeLeftover(page, csrf.csrf_token)

  await page.goto('/admin/clusters')
  await page.getByRole('button', { name: 'Add cluster' }).first().click()
  const form = page.getByRole('dialog')
  await form.getByLabel('Name', { exact: true }).fill(NAME)
  await form.getByLabel('Environment', { exact: true }).click()
  await page.getByTitle('Production').click()
  const hosts = form.getByLabel('Node URLs')
  await hosts.fill('https://localhost:9202')
  await hosts.press('Enter')
  await form.getByLabel('Password', { exact: true }).fill('esm-monitor-pass')
  await form.getByPlaceholder('-----BEGIN CERTIFICATE-----').fill(CA_PEM)

  await form.getByRole('button', { name: 'Test connection' }).click()
  await expect(form.getByText('Connected to "prod-b" (Elasticsearch 8.19.25)')).toBeVisible()
  await expect(form.getByText('Users, roles and API keys')).toBeVisible()

  await form.getByRole('button', { name: 'Add cluster' }).click()
  // The dialog closes when the portal has saved it: allow for a busy machine (parallel tests, collections).
  await expect(form).toBeHidden({ timeout: 20_000 })
  await expect(page.getByRole('link', { name: NAME })).toBeVisible()

  // The worker picks the new cluster up within ~15 seconds and collects it right away.
  await page.goto('/')
  const card = page.locator('.ant-card').filter({ hasText: NAME })
  await expect(card).toBeVisible()
  await expect(card.getByText('8.19.25')).toBeVisible({ timeout: 60_000 })

  // Its indices come a few seconds after its version (a later job): wait for them before opening the tab.
  const id = ((await (await page.request.get('/api/admin/clusters')).json()) as Admin[]).find((c) => c.name === NAME)?.id
  await expect
    .poll(async () => JSON.stringify(await (await page.request.get(`/api/clusters/${id}/indices`)).json()), { timeout: 60_000 })
    .toContain('orders-prod')
  await card.click()
  await expect(page.getByRole('heading', { name: NAME })).toBeVisible()
  await page.getByRole('tab', { name: 'Indices' }).click()
  await expect(page.getByText('orders-prod')).toBeVisible()

  await page.goto('/admin/clusters')
  await page.getByRole('row').filter({ hasText: NAME }).getByRole('button', { name: 'Remove' }).click()
  await page.getByRole('tooltip').getByRole('button', { name: 'Remove' }).click()
  await expect(page.getByRole('link', { name: NAME })).toHaveCount(0)
})
