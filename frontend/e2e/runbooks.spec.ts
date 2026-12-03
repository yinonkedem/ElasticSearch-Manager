import { readFileSync } from 'node:fs'

import { expect, test } from '@playwright/test'

import { ADMIN, ADMIN_PASSWORD, signIn } from './accounts'

// The import replaces the portal's runbooks with the ones in the .zip (the others are kept as removed): run it on a
// dev portal. A Filebeat topic with a runbook for Kubernetes and one for VMs, a script, and a variable.
test('runbooks from a git .zip: check, apply, a topic per platform, values in the commands', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await signIn(page, ADMIN, ADMIN_PASSWORD)
  await page.goto('/runbooks')
  await page.getByRole('button', { name: 'Import from git' }).first().click()
  const dialog = page.getByRole('dialog')
  await dialog.locator('input[type=file]').setInputFiles({
    name: 'runbooks-main.zip',
    mimeType: 'application/zip',
    buffer: readFileSync(new URL('./fixtures/runbooks.zip', import.meta.url)),
  })
  await dialog.getByRole('button', { name: 'Check' }).click()
  await expect(dialog.getByText(/Nothing is kept until you apply them|Everything is up to date/)).toBeVisible()
  const apply = dialog.getByRole('button', { name: /Apply \d+ changes/ })
  if (await apply.isEnabled()) {
    await apply.click()
    await expect(dialog.getByText(/^Imported:/)).toBeVisible()
  }
  await dialog.getByRole('button', { name: /Done|Cancel/ }).first().click()

  const filebeat = page.locator('.ant-card').filter({ hasText: 'Filebeat' })
  await expect(filebeat.getByRole('link', { name: /On Kubernetes/ })).toBeVisible()
  await filebeat.getByRole('link', { name: /On VMs/ }).click()
  await expect(page.getByRole('heading', { name: 'Filebeat on the RHEL servers' })).toBeVisible()
  await page.getByText('On Kubernetes', { exact: true }).click() // the switch under the title
  await expect(page.getByRole('heading', { name: 'Filebeat on ECK' })).toBeVisible()

  // The value of this environment, in the commands; the password is never asked for.
  await page.getByRole('button', { name: /Your values/ }).first().click()
  const drawer = page.getByRole('dialog')
  await expect(drawer.getByPlaceholder(/A password/)).toBeDisabled()
  const harbor = drawer.getByPlaceholder('harbor.example.local')
  await harbor.fill(`harbor-e2e-${Date.now().toString(36)}.local`)
  const value = await harbor.inputValue()
  await drawer.getByRole('button', { name: /Save/ }).click()
  await expect(page.locator('mark.esm-md-var', { hasText: value })).toHaveCount(2)

  // The script, with the command that runs it.
  await page.getByRole('link', { name: 'the script' }).click()
  await expect(page.getByRole('heading', { name: 'push-images.sh' })).toBeVisible()
  await expect(page.locator('code').filter({ hasText: `export HARBOR=${value}` })).toBeVisible()
  await expect(page.locator('code').filter({ hasText: 'bash scripts/push-images.sh /data/images' })).toBeVisible()
})
