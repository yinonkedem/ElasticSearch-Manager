import { expect, request, test } from '@playwright/test'

import { ADMIN, ADMIN_PASSWORD, signIn } from './accounts'

// Needs the dev portal and the dev stack: the test gives an AD group access like the role catalog_reader, for
// other index patterns, on es-dev (with the elastic account), checks the cluster, then deletes what it made.
const ES_DEV = process.env.ESM_E2E_ES_DEV ?? 'https://127.0.0.1:9204'
const ES_USER = 'elastic'
const ES_PASSWORD = process.env.ES_PASSWORD ?? 'esm-dev-pass'


test('access for an AD group like an existing role, for other patterns: dry run, apply, check', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 })
  const role = `e2e-orders-readers-${Date.now().toString(36)}`
  const es = await request.newContext({
    baseURL: ES_DEV,
    ignoreHTTPSErrors: true, // the dev stack's own CA
    httpCredentials: { username: ES_USER, password: ES_PASSWORD, send: 'always' },
  })
  try {
    await signIn(page, ADMIN, ADMIN_PASSWORD)
    await page.goto('/admin/automations')
    await page.getByRole('link', { name: 'Access for an AD group, like an existing role' }).click()
    await page.getByRole('combobox', { name: 'Cluster' }).click()
    await page.getByTitle('Development', { exact: true }).click()
    await page.getByRole('combobox', { name: 'Copy the privileges of' }).fill('catalog_reader')
    await page.getByLabel('New role').fill(role)
    await page.getByRole('combobox', { name: 'Index patterns' }).fill('e2e-orders-*,')
    await page.getByLabel('AD group').fill('CN=E2E-Orders-Read,OU=Groups,DC=example,DC=local')
    await page.getByRole('button', { name: /Dry run/ }).click()
    await expect(page.getByText('2 to create, 0 to update, 0 unchanged')).toBeVisible()

    await page.getByRole('button', { name: /Apply…/ }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByLabel('User name').fill(ES_USER)
    await dialog.getByLabel('Password').fill(ES_PASSWORD)
    await dialog.getByRole('checkbox', { name: /Keep it in this tab/ }).uncheck()
    await dialog.getByRole('button', { name: 'Apply', exact: true }).click()
    await expect(page.getByText('Applied on Development')).toBeVisible()

    // On the cluster: the copied privileges on the new patterns, and the group mapped to the role.
    const source = (await (await es.get('/_security/role/catalog_reader')).json()) as Record<string, { indices: { privileges: string[] }[] }>
    const made = (await (await es.get(`/_security/role/${role}`)).json()) as Record<string, { indices: { names: string[]; privileges: string[] }[]; metadata: Record<string, string> }>
    expect(made[role]?.indices.map((entry) => entry.names)).toEqual(source.catalog_reader?.indices.map(() => ['e2e-orders-*']))
    expect(made[role]?.indices.map((entry) => entry.privileges)).toEqual(source.catalog_reader?.indices.map((entry) => entry.privileges))
    expect(made[role]?.metadata.copied_from).toBe('catalog_reader')
    const mapping = (await (await es.get(`/_security/role_mapping/${role}`)).json()) as Record<string, { roles: string[] }>
    expect(mapping[role]?.roles).toEqual([role])

    await page.getByRole('button', { name: /Dry run/ }).click()
    await expect(page.getByText('0 to create, 0 to update, 2 unchanged')).toBeVisible()
    await page.goto('/admin/automations?tab=runs')
    await expect(page.getByRole('cell', { name: 'Development' }).first()).toBeVisible()
  } finally {
    await es.delete(`/_security/role_mapping/${role}`)
    await es.delete(`/_security/role/${role}`)
    await es.dispose()
  }
})
