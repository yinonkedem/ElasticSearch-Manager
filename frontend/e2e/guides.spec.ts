import { expect, request, test } from '@playwright/test'

import { ADMIN, ADMIN_PASSWORD, signIn } from './accounts'

// Needs the dev portal and the developer bob (make seed-portal). Every guide a test writes carries its stamp in
// the title and is deleted at the end, even when the test fails.

async function deleteGuides(stamp: string) {
  const api = await request.newContext({ baseURL: test.info().project.use.baseURL })
  const login = await api.post('/api/auth/login', { data: { username: ADMIN, password: ADMIN_PASSWORD } })
  const { csrf_token: csrf } = (await login.json()) as { csrf_token: string }
  const found = (await (await api.get('/api/guides', { params: { q: stamp } })).json()) as { slug: string }[]
  for (const guide of found) await api.delete(`/api/guides/${guide.slug}`, { headers: { 'X-CSRF-Token': csrf } })
  await api.dispose()
}

test('the DBA writes a guide and a runbook; a developer reads only the guide', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const stamp = Date.now().toString(36)
  const title = `Send logs with Logstash ${stamp}`
  const runbook = `Deploy a new cluster ${stamp}`
  try {
    await signIn(page, ADMIN, ADMIN_PASSWORD)
    await page.goto('/guides')
    await page.getByRole('button', { name: 'New guide' }).click()
    await page.getByLabel('Title').fill(title)
    await page.getByLabel('Summary').fill('Open the firewall first, then create the pipeline in Kibana')
    await page.getByRole('combobox', { name: 'Tags' }).fill('logstash')
    await page.keyboard.press('Enter')
    await page.getByText('Markdown', { exact: true }).click() // the visual editor is the first choice
    await page
      .getByLabel('Text (Markdown)')
      .fill('## Before you start\n\n- [ ] Open a FW ticket to port 9200\n\n## Steps\n\n1. Create the pipeline:\n\n   ```\n   PUT _logstash/pipeline/orders\n   ```\n')
    await expect(page.getByRole('heading', { name: 'Steps' })).toBeVisible() // the preview
    await page.getByRole('button', { name: 'Save' }).click()
    await expect(page).toHaveURL(new RegExp(`/guides/send-logs-with-logstash-${stamp}$`))
    const guide = page.url()
    await expect(page.getByText('0 of 1 steps done')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Copy the code' })).toBeVisible()

    await page.goto('/guides/new')
    await page.getByLabel('Title').fill(runbook)
    await page.getByRole('radio', { name: 'DBA team only (a runbook)' }).check()
    // Markdown again: the browser remembers the choice.
    await page.getByLabel('Text (Markdown)').fill('1. Ask for three VMs\n2. Install Elasticsearch')
    await page.getByRole('button', { name: 'Save' }).click()
    await expect(page).toHaveURL(new RegExp(`/guides/deploy-a-new-cluster-${stamp}$`))
    await expect(page.getByText('DBA team only', { exact: true })).toBeVisible()
    const teamOnly = page.url()

    // A developer reads the guide and ticks its checklist; the runbook does not exist for them.
    await signIn(page, 'bob', 'dev-portal-pass')
    await page.goto('/guides')
    await expect(page.getByRole('link', { name: title })).toBeVisible()
    await expect(page.getByRole('link', { name: runbook })).toHaveCount(0)
    await page.goto(teamOnly)
    await expect(page.getByText('Guide not found')).toBeVisible()
    await page.goto(guide)
    await expect(page.getByRole('button', { name: 'Edit' })).toHaveCount(0)
    await page.getByRole('checkbox', { name: 'Open a FW ticket to port 9200' }).check()
    await expect(page.getByText('1 of 1 steps done')).toBeVisible()

    // The DBA deletes the guide from its page.
    await signIn(page, ADMIN, ADMIN_PASSWORD)
    await page.goto(guide)
    await page.getByRole('button', { name: 'Delete' }).click()
    await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click()
    await expect(page).toHaveURL(/\/guides$/)
    await expect(page.getByRole('link', { name: title })).toHaveCount(0)
  } finally {
    await deleteGuides(stamp)
  }
})

test('Markdown files are imported as runbooks', async ({ page }) => {
  const stamp = Date.now().toString(36)
  try {
    await signIn(page, ADMIN, ADMIN_PASSWORD)
    await page.goto('/guides')
    await page.getByRole('button', { name: 'Import files…' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.locator('input[type=file]').setInputFiles({
      name: `connect-s3-${stamp}.md`,
      mimeType: 'text/markdown',
      buffer: Buffer.from(`# Connect S3 ${stamp}\n\nPut the keys in the keystore of every node.\n`),
    })
    await dialog.getByRole('button', { name: 'Import' }).click()
    await expect(dialog.getByText('1 guide(s) imported')).toBeVisible()
    await dialog.getByRole('link', { name: `Connect S3 ${stamp}` }).click()
    await expect(page).toHaveURL(new RegExp(`/guides/connect-s3-${stamp}$`))
    await expect(page.getByText('DBA team only', { exact: true })).toBeVisible()
    await expect(page.getByText('Put the keys in the keystore of every node.')).toBeVisible()
  } finally {
    await deleteGuides(stamp)
  }
})
