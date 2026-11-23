import { expect, request, test } from '@playwright/test'

import { ADMIN, ADMIN_PASSWORD, signIn } from './accounts'

// The DBA team lists another environment's portal; everyone sees the link at the top of every page, opening that
// portal in a new tab on the same kind of page. The links the portal had before are put back at the end.
test('links to the other environments’ portals, on every page', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const api = await request.newContext({ baseURL: test.info().project.use.baseURL })
  const login = await api.post('/api/auth/login', { data: { username: ADMIN, password: ADMIN_PASSWORD } })
  const { csrf_token: csrf } = (await login.json()) as { csrf_token: string }
  const headers = { 'X-CSRF-Token': csrf }
  const before = (await (await api.get('/api/system/portal-links')).json()) as unknown[]
  await api.put('/api/system/portal-links', { headers, data: { links: [] } })
  try {
    await signIn(page, ADMIN, ADMIN_PASSWORD)
    await page.goto('/admin/environments')
    await page.getByRole('button', { name: 'Add a portal' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByLabel('Name').fill('Production')
    await dialog.getByLabel('Address').fill('ftp://esm.prod.example.local')
    await dialog.getByRole('button', { name: 'Save' }).click()
    await expect(dialog.getByText('A web address, for example https://esm.prod.example.local')).toBeVisible()
    await dialog.getByLabel('Address').fill('https://esm.prod.example.local/')
    await dialog.getByRole('button', { name: 'Save' }).click()
    await expect(dialog).toBeHidden()
    await expect(page.getByRole('link', { name: 'https://esm.prod.example.local', exact: true })).toBeVisible()

    // At the top of every page, opening the same kind of page in a new tab.
    const others = page.getByRole('navigation', { name: 'Other environments' })
    const production = others.getByRole('link', { name: 'Production portal, in a new tab: https://esm.prod.example.local' })
    await expect(production).toHaveAttribute('href', 'https://esm.prod.example.local/admin/environments')
    await expect(production).toHaveAttribute('target', '_blank')
    await page.goto('/catalog')
    await expect(production).toHaveAttribute('href', 'https://esm.prod.example.local/catalog')

    // A developer sees it too.
    await signIn(page, 'bob', 'dev-portal-pass')
    await expect(production).toHaveAttribute('href', 'https://esm.prod.example.local/')
  } finally {
    await api.put('/api/system/portal-links', { headers, data: { links: before } })
    await api.dispose()
  }
})
