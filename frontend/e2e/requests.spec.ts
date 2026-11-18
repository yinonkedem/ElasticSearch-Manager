import { expect, type Page, test } from '@playwright/test'

// Needs the dev portal with the dev cluster collected and the developer bob (make seed-portal).
// Nothing is changed on the cluster: the test stops at the dry run, then cancels the request.
const SHOTS = process.env.ESM_E2E_SHOTS

async function shot(page: Page, name: string) {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true })
}

async function signIn(page: Page, username: string, password: string) {
  await page.context().clearCookies()
  await page.goto('/login')
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).not.toHaveURL(/\/login/)
}

const SAMPLE = JSON.stringify({
  '@timestamp': '2026-11-17T10:00:00.000Z',
  message: 'parcel 77 left the warehouse',
  parcel: { id: 77, weight_kg: 1.25 },
  warehouse: { code: 'TLV-1', ip: '10.20.30.40' },
})

test('a developer asks, the DBA approves on a cluster with room and dry runs the plan', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const slug = `e2e-${Date.now().toString(36)}`

  await signIn(page, 'bob', 'dev-portal-pass')
  await page.goto('/requests')
  await page.getByRole('button', { name: 'New request' }).click()
  await page.getByLabel('What you need, in a few words').fill('Parcel tracking (e2e)')
  await page.getByLabel('Project short name').fill(slug)
  await page.getByLabel('Project name').fill('Parcel tracking')
  await page.getByLabel('Contact name').fill('Bob')
  await page.getByRole('button', { name: 'Next' }).click()
  await expect(page).toHaveURL(/\/requests\/\d+\/edit\?step=1/)

  await page.getByLabel('Name', { exact: true }).fill('parcels')
  await page.getByLabel('One example document (JSON)').fill(SAMPLE)
  await page.getByRole('button', { name: /Fill in the fields from the example/ }).click()
  // The rows, not the message: messages vanish after a few seconds.
  await expect(page.getByLabel('Field name')).toHaveCount(8)
  await page.getByLabel('Documents per day').fill('3000000')
  await shot(page, '1-wizard-data')
  // Each Next saves first: wait for the step to change before the next click.
  await page.getByRole('button', { name: 'Next' }).click()
  await expect(page).toHaveURL(/step=2/)
  await page.getByRole('button', { name: 'Next' }).click()
  await expect(page).toHaveURL(/step=3/)
  await expect(page.getByText('Complete: you can send it to the DBA team.')).toBeVisible()
  await expect(page.getByText(`logs-${slug.replace('-', '_')}.parcels-dev`)).toBeVisible()
  await shot(page, '2-wizard-review')
  await page.getByRole('button', { name: 'Send for review' }).click()
  await expect(page.getByText('waiting for review')).toBeVisible()
  const url = page.url()

  await signIn(page, process.env.ESM_E2E_USER ?? 'admin', process.env.ESM_E2E_PASSWORD ?? 'admin-dev-password')
  await page.goto(`${url}?tab=recommendation`)
  const row = page.getByRole('row', { name: /Development/ })
  await row.getByRole('radio').check()
  await shot(page, '3-review')
  await page.getByRole('button', { name: /Approve$/ }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByText('approved', { exact: true })).toBeVisible()

  await page.getByRole('tab', { name: 'Setup' }).click()
  await page.getByRole('button', { name: 'Dry run' }).click()
  await expect(page.getByRole('cell', { name: /create/ })).toHaveCount(8)
  await shot(page, '4-setup-dry-run')
  await page.getByRole('tab', { name: 'Guide' }).click()
  await expect(page.getByText('Your setup')).toBeVisible()
  await expect(page.getByText(`/logs-${slug.replace('-', '_')}.parcels-dev/_bulk`)).toBeVisible()
  await shot(page, '5-guide')

  // Leave nothing behind: cancel the request and remove the project made on approval.
  await page.getByRole('button', { name: 'Cancel request' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Cancel request' }).click()
  await expect(page.getByText('cancelled', { exact: true })).toBeVisible()
  const csrf = await page.evaluate(async () => {
    const me = await fetch('/api/auth/me').then((r) => r.json() as Promise<{ csrf_token: string }>)
    return me.csrf_token
  })
  const projects = (await (await page.request.get('/api/projects')).json()) as { id: number; slug: string }[]
  const project = projects.find((p) => p.slug === slug)
  expect(project).toBeDefined()
  const removed = await page.request.delete(`/api/projects/${project?.id}`, { headers: { 'X-CSRF-Token': csrf } })
  expect(removed.ok()).toBeTruthy()
})
