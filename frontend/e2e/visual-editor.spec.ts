import { expect, request, test } from '@playwright/test'

import { ADMIN, ADMIN_PASSWORD, signIn } from './accounts'

// A guide written in the visual editor: toolbar, keyboard shortcuts, a table, a picture, a link and a warning. The
// page shows it, and it is kept as Markdown. The guide is deleted at the end, even when the test fails.

// The smallest PNG: one pixel.
const PIXEL = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64')

test('the DBA writes a guide in the visual editor; it is kept as Markdown', async ({ page }) => {
  test.setTimeout(90_000)
  await page.setViewportSize({ width: 1440, height: 1000 })
  const stamp = Date.now().toString(36)
  const slug = `visual-guide-${stamp}`
  try {
    await signIn(page, ADMIN, ADMIN_PASSWORD)
    await page.goto('/guides/new')
    await page.getByLabel('Title').fill(`Visual guide ${stamp}`)

    // The visual editor is the first choice; the new guide's outline shows as the page shows it.
    const editor = page.getByRole('textbox', { name: 'Text of the guide' })
    await expect(editor.getByRole('heading', { name: 'Before you start' })).toBeVisible()
    await editor.click()
    await page.keyboard.press('ControlOrMeta+a')
    await page.keyboard.press('Backspace')

    // "## " makes a heading as in Markdown; Ctrl/⌘+B is bold.
    await page.keyboard.type('## Prepare')
    await expect(page.getByRole('combobox', { name: 'Text style' })).toBeVisible()
    await expect(page.getByRole('toolbar', { name: 'Formatting' }).getByText('Heading 1')).toBeVisible()
    await page.keyboard.press('Enter')
    await page.keyboard.type('Open the firewall to ')
    await page.keyboard.press('ControlOrMeta+b')
    await page.keyboard.type('port 9200')
    await page.keyboard.press('ControlOrMeta+b')
    await page.keyboard.press('Enter')
    await page.getByRole('button', { name: 'Numbered steps' }).click()
    await page.keyboard.type('Ask for three VMs')
    await page.keyboard.press('Enter')
    await page.keyboard.type('Install Elasticsearch')
    await page.keyboard.press('Enter')
    await page.keyboard.press('Enter') // out of the list
    await page.keyboard.type('שלום, זו פסקה בעברית עם כמה מילים')
    await page.keyboard.press('Enter')
    await page.getByRole('button', { name: 'Table' }).click()
    for (const cell of ['Port', 'Why', '9200', 'HTTPS']) {
      await page.keyboard.type(cell)
      await page.keyboard.press('Tab')
    }
    await expect(editor.locator('table tr')).toHaveCount(3)

    // A Hebrew paragraph reads right to left, as on the page.
    await expect(editor.getByText('שלום, זו פסקה בעברית עם כמה מילים')).toHaveAttribute('dir', 'rtl')

    // A picture after the table, then a warning box.
    await editor.locator('p').last().click()
    await page.getByRole('toolbar', { name: 'Formatting' }).locator('input[type=file]').setInputFiles({ name: 'shot.png', mimeType: 'image/png', buffer: PIXEL })
    await expect(editor.locator('img[alt="shot"]')).toBeVisible()
    await page.keyboard.press('Enter')
    await page.getByRole('button', { name: /Note/ }).click()
    await page.getByRole('menuitem', { name: 'Warning' }).click()
    await expect(editor).toBeFocused()
    await page.keyboard.type('Never use the elastic user.')
    await expect(editor.locator('[data-callout="warning"]')).toContainText('Never use the elastic user.')

    // A link on a word: select it, Ctrl/⌘+K.
    await editor.getByText('Open the firewall to').dblclick({ position: { x: 60, y: 8 } })
    await page.keyboard.press('ControlOrMeta+k')
    const box = page.getByRole('dialog')
    await box.getByRole('textbox', { name: 'Address' }).fill('/guides')
    await box.getByRole('textbox', { name: 'Address' }).press('Enter')
    await expect(editor.getByRole('link')).toHaveCount(1)

    await page.getByRole('button', { name: 'Save' }).click()
    await expect(page).toHaveURL(new RegExp(`/guides/${slug}$`))

    // The page, as readers see it.
    await expect(page.getByRole('heading', { name: 'Prepare' })).toBeVisible()
    await expect(page.locator('.esm-md strong', { hasText: 'port 9200' })).toBeVisible()
    await expect(page.locator('.esm-md ol li')).toHaveCount(2)
    await expect(page.getByRole('columnheader', { name: 'Port' })).toBeVisible()
    await expect(page.locator('.esm-md-alert')).toContainText('Never use the elastic user.')
    await expect(page.getByRole('img', { name: 'shot' })).toBeVisible()

    // Kept as Markdown.
    const guide = (await (await page.request.get(`/api/guides/${slug}`)).json()) as { body: string }
    expect(guide.body).toContain('## Prepare\n\n')
    expect(guide.body).toContain('**port 9200**')
    expect(guide.body).toMatch(/\[\w+\]\(\/guides\)/)
    expect(guide.body).toContain('1. Ask for three VMs\n2. Install Elasticsearch')
    expect(guide.body).toContain('| Port | Why |\n| --- | --- |\n| 9200 | HTTPS |')
    expect(guide.body).toMatch(/!\[shot\]\(\/api\/guides\/images\/\d+\)/)
    expect(guide.body).toContain('> [!WARNING]\n> Never use the elastic user.')

    // Opening it again changes nothing: leaving asks nothing.
    await page.getByRole('button', { name: 'Edit' }).click()
    await expect(editor.getByRole('heading', { name: 'Prepare' })).toBeVisible()
    await page.getByRole('button', { name: 'Cancel' }).click()
    await expect(page).toHaveURL(new RegExp(`/guides/${slug}$`))

    // The same text in Markdown, and back.
    await page.getByRole('button', { name: 'Edit' }).click()
    await page.getByText('Markdown', { exact: true }).click()
    await expect(page.getByRole('textbox', { name: 'Text (Markdown)' })).toHaveValue(guide.body)
    await page.getByText('Visual', { exact: true }).click()
    await expect(editor.getByRole('heading', { name: 'Prepare' })).toBeVisible()
  } finally {
    const api = await request.newContext({ baseURL: test.info().project.use.baseURL })
    const login = await api.post('/api/auth/login', { data: { username: ADMIN, password: ADMIN_PASSWORD } })
    const { csrf_token: csrf } = (await login.json()) as { csrf_token: string }
    await api.delete(`/api/guides/${slug}`, { headers: { 'X-CSRF-Token': csrf } })
    await api.dispose()
  }
})

// A long guide is written to Markdown after a pause in typing; saving at once still saves what was just typed.
test('a long guide saved right after typing keeps the last words', async ({ page }) => {
  test.setTimeout(90_000)
  const stamp = Date.now().toString(36)
  const lines = Array.from({ length: 3000 }, (_, n) => `Step ${n} opens the **firewall** for \`logs-${n}\` and checks it.`)
  const api = await request.newContext({ baseURL: test.info().project.use.baseURL })
  const login = await api.post('/api/auth/login', { data: { username: ADMIN, password: ADMIN_PASSWORD } })
  const { csrf_token: csrf } = (await login.json()) as { csrf_token: string }
  const headers = { 'X-CSRF-Token': csrf }
  const made = (await (
    await api.post('/api/guides', { headers, data: { title: `Long guide ${stamp}`, audience: 'team', body: lines.join('\n\n') } })
  ).json()) as { slug: string }
  try {
    await signIn(page, ADMIN, ADMIN_PASSWORD)
    await page.goto(`/guides/${made.slug}/edit`)
    const editor = page.getByRole('textbox', { name: 'Text of the guide' })
    await editor.getByText('Step 0 opens the').click()
    await page.keyboard.press('End')
    await page.keyboard.type(' First words.')
    await page.keyboard.press('End')
    await page.keyboard.type(' Last words.')
    await page.getByRole('button', { name: 'Save' }).click()
    await expect(page).toHaveURL(new RegExp(`/guides/${made.slug}$`))
    const guide = (await (await api.get(`/api/guides/${made.slug}`)).json()) as { body: string }
    expect(guide.body.split('\n\n')[0]).toBe('Step 0 opens the **firewall** for `logs-0` and checks it. First words. Last words.')
    expect(guide.body.split('\n\n')).toHaveLength(3000)
  } finally {
    await api.delete(`/api/guides/${made.slug}`, { headers })
    await api.dispose()
  }
})
