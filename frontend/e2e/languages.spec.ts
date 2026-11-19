import { expect, type Page, test } from '@playwright/test'

// Hebrew, right to left, and the dark theme, chosen in the user menu and remembered in the account. Needs the
// dev portal with the seeded dev stack collected. Uses its own viewer account (made on first run), so the other
// tests, which run at the same time as admin, keep reading English.
const SHOTS = process.env.ESM_E2E_SHOTS
const USER = 'e2e-languages'
const PASSWORD = 'e2e-languages-pass-1'

test.beforeAll(async ({ request }) => {
  const login = await request.post('/api/auth/login', { data: { username: 'admin', password: 'admin-dev-password' } })
  const { csrf_token: csrf } = await login.json()
  const created = await request.post('/api/admin/users', {
    headers: { 'X-CSRF-Token': csrf },
    data: { username: USER, password: PASSWORD, roles: ['viewer'] },
  })
  expect([200, 201, 409]).toContain(created.status()) // 409: made on an earlier run
})

async function signIn(page: Page) {
  await page.context().clearCookies()
  await page.goto('/login')
  await page.getByLabel('Username').fill(USER)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page).not.toHaveURL(/\/login/)
}

async function choose(page: Page, menu: RegExp, item: RegExp) {
  await page.locator('header').getByText(USER).click()
  await page.getByRole('menuitem', { name: menu }).hover()
  await page.getByRole('menuitem', { name: item }).click()
}

async function resetChoices(page: Page) {
  // Back to the browser's language and the computer's theme, for the other tests (they read English).
  await page.evaluate(async () => {
    const me = await (await fetch('/api/auth/me')).json()
    await fetch('/api/auth/me/preferences', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': me.csrf_token },
      body: JSON.stringify({ language: null, theme: null }),
    })
    window.localStorage.removeItem('esm.language')
    window.localStorage.removeItem('esm.theme')
  })
}

test('Hebrew, right to left and dark, remembered in the account, with nothing loaded from outside', async ({ page }) => {
  const portal = new URL(test.info().project.use.baseURL ?? 'http://localhost:8080').origin
  const outside: string[] = []
  page.on('request', (request) => {
    if (new URL(request.url()).origin !== portal) outside.push(request.url())
  })
  await page.setViewportSize({ width: 1440, height: 900 })
  await signIn(page)
  try {
    await choose(page, /Language/, /עברית/)
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
    await expect(page.locator('html')).toHaveAttribute('lang', 'he')
    await expect(page.getByRole('menuitem', { name: /קטלוג נתונים/ })).toBeVisible()

    // Written by the server, in the reader's language: the advisor's rules.
    await page.goto('/advisor?tab=rules')
    await expect(page.getByText('יותר מדי shards לכמות הנתונים').first()).toBeVisible()

    await choose(page, /ערכת נושא/, /כהה/)
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    const background = await page.evaluate(() => getComputedStyle(document.body).backgroundColor)
    expect(background).toBe('rgb(0, 0, 0)')

    // Remembered in the account: a new browser session (no local storage) signs in Hebrew and dark.
    await page.evaluate(() => window.localStorage.clear())
    await signIn(page)
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/hebrew-dark.png` })
  } finally {
    await resetChoices(page)
  }
  expect(outside).toEqual([])
})
