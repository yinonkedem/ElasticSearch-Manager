import { readFileSync } from 'node:fs'

import { expect, request, test } from '@playwright/test'

import { ADMIN, ADMIN_PASSWORD, signIn } from './accounts'

// A Word document becomes a guide, and stays on it for readers to download. The guide is deleted at the end.
test('a Word document becomes a guide with its original kept', async ({ page }) => {
  const stamp = Date.now().toString(36)
  const slug = `e2e-logstash-${stamp}`
  try {
    await signIn(page, ADMIN, ADMIN_PASSWORD)
    await page.goto('/guides')
    await page.getByRole('button', { name: 'Import files…' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.locator('input[type=file]').setInputFiles({
      name: `${slug}.docx`,
      mimeType: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
      buffer: readFileSync(new URL('./fixtures/logstash-guide.docx', import.meta.url)),
    })
    await dialog.getByRole('radio', { name: 'Everyone who signs in' }).check()
    await dialog.getByRole('button', { name: 'Import' }).click()
    await expect(dialog.getByText('1 guide(s) imported')).toBeVisible()
    await dialog.getByRole('link', { name: 'Send logs with Logstash' }).click()
    await expect(page).toHaveURL(new RegExp(`/guides/${slug}$`))
    await expect(page.getByRole('heading', { name: 'Before you start' })).toBeVisible()
    await expect(page.getByText('firewall', { exact: true })).toBeVisible()
    const original = page.getByRole('link', { name: `${slug}.docx` })
    await expect(original).toBeVisible()
    const [download] = await Promise.all([page.waitForEvent('download'), original.click()])
    expect(download.suggestedFilename()).toBe(`${slug}.docx`)
  } finally {
    const api = await request.newContext({ baseURL: test.info().project.use.baseURL })
    const login = await api.post('/api/auth/login', { data: { username: ADMIN, password: ADMIN_PASSWORD } })
    const { csrf_token: csrf } = (await login.json()) as { csrf_token: string }
    await api.delete(`/api/guides/${slug}`, { headers: { 'X-CSRF-Token': csrf } })
    await api.dispose()
  }
})
