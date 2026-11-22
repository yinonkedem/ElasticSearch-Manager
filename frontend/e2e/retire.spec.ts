import { expect, request, test } from '@playwright/test'

import { ADMIN, ADMIN_PASSWORD, signIn } from './accounts'

// A throwaway project with the developer bob in it: he asks for a change (the draft starts from the project and
// is cancelled), then retires it; the DBA team sets the retirement up on the dev cluster (the project has
// nothing there, so nothing changes), and reads its report. The project is deleted at the end.
const ES_USER = 'elastic'
const ES_PASSWORD = process.env.ES_PASSWORD ?? 'esm-dev-pass'

test('anyone in a project asks to change or retire it; retiring keeps the data', async ({ page }) => {
  test.setTimeout(90_000)
  await page.setViewportSize({ width: 1440, height: 1000 })
  const slug = `e2e-retire-${Date.now().toString(36)}`
  const api = await request.newContext({ baseURL: test.info().project.use.baseURL })
  const login = await api.post('/api/auth/login', { data: { username: ADMIN, password: ADMIN_PASSWORD } })
  const headers = { 'X-CSRF-Token': ((await login.json()) as { csrf_token: string }).csrf_token }
  const project = (await (await api.post('/api/projects', { headers, data: { slug, name: `Retire test ${slug}` } })).json()) as { id: number }
  const users = (await (await api.get('/api/admin/users')).json()) as { id: number; username: string }[]
  const bob = users.find((u) => u.username === 'bob')
  expect(bob).toBeDefined()
  await api.put(`/api/projects/${project.id}/members/${bob?.id}`, { headers, data: { role: 'member' } })
  try {
    // Bob asks for a change: the draft opens with the project's short name kept; he cancels it.
    await signIn(page, 'bob', 'dev-portal-pass')
    await page.goto(`/projects/${project.id}`)
    await page.getByRole('button', { name: /Ask for a change/ }).click()
    await expect(page.getByText(`A change to ${slug}`)).toBeVisible()
    await expect(page.locator('[data-tour="request-slug"]')).toBeDisabled()
    const change = page.url().match(/\/requests\/(\d+)\/edit/)?.[1]
    await page.goto(`/requests/${change}`)
    await page.getByRole('button', { name: 'Cancel request' }).click()
    await page.getByRole('dialog').getByRole('button', { name: 'Cancel request' }).click()
    await expect(page.getByText('cancelled', { exact: true })).toBeVisible()

    // Bob retires it.
    await page.goto(`/projects/${project.id}`)
    await page.getByRole('button', { name: /Retire the project/ }).click()
    await page.getByRole('button', { name: 'Open a retire request' }).click()
    await expect(page.getByText('The data stays.')).toBeVisible()
    await page.getByLabel('Why the project stops').fill('The e2e test is done with it')
    await page.getByRole('button', { name: 'Send for review' }).click()
    await expect(page.getByText('waiting for review')).toBeVisible()
    const retire = page.url()

    // The DBA team reviews it and sets it up: access off, data kept.
    await signIn(page, ADMIN, ADMIN_PASSWORD)
    await page.goto(retire)
    await page.getByRole('button', { name: 'Start review' }).click()
    await expect(page.getByText('in review', { exact: true })).toBeVisible()
    await page.getByRole('tab', { name: 'Review' }).click()
    await page.getByRole('combobox').click()
    await page.getByTitle('Development', { exact: true }).click()
    await page.getByRole('button', { name: /Approve/ }).click()
    await page.getByRole('dialog').getByRole('button', { name: 'Approve' }).click()
    await page.getByRole('tab', { name: 'Setup' }).click()
    await page.getByRole('button', { name: /Dry run/ }).click()
    await expect(page.getByText('Already removed.').first()).toBeVisible()
    await page.getByRole('button', { name: /Apply…/ }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByLabel('User name').fill(ES_USER)
    await dialog.getByLabel('Password').fill(ES_PASSWORD)
    await dialog.getByRole('checkbox', { name: /Keep it in this tab/ }).uncheck()
    await dialog.getByRole('button', { name: 'Apply', exact: true }).click()
    await expect(page.getByText("The project is retired: its access is off, and its data stays until the DBA team deletes it.")).toBeVisible()

    // Its report, with the delete script for the DBA team.
    await page.goto(`/projects/${project.id}/report`)
    await expect(page.getByText(`Report: Retire test ${slug}`)).toBeVisible()
    await expect(page.getByRole('button', { name: /Delete script/ })).toBeVisible()
  } finally {
    await api.delete(`/api/projects/${project.id}`, { headers })
    await api.dispose()
  }
})
