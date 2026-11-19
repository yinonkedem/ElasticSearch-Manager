import { type FullConfig, request } from '@playwright/test'

import { ADMIN, ADMIN_PASSWORD, FIRST_ADMIN } from './accounts'

/** Makes the tests' own admin account (once), and puts its language and theme back to the browser's. */
export default async function globalSetup(config: FullConfig) {
  if (process.env.ESM_E2E_USER) return // an existing account, as it is
  const baseURL = config.projects[0]?.use.baseURL ?? 'http://localhost:8080'
  const first = await request.newContext({ baseURL })
  const login = await first.post('/api/auth/login', { data: FIRST_ADMIN })
  if (!login.ok()) throw new Error(`Cannot sign in as ${FIRST_ADMIN.username}: ${login.status()}`)
  const { csrf_token: csrf } = (await login.json()) as { csrf_token: string }
  const created = await first.post('/api/admin/users', {
    headers: { 'X-CSRF-Token': csrf },
    data: { username: ADMIN, password: ADMIN_PASSWORD, roles: ['admin'] },
  })
  if (![200, 201, 409].includes(created.status())) throw new Error(`Cannot make ${ADMIN}: ${await created.text()}`)
  await first.dispose()

  const own = await request.newContext({ baseURL })
  const session = await own.post('/api/auth/login', { data: { username: ADMIN, password: ADMIN_PASSWORD } })
  if (!session.ok()) throw new Error(`Cannot sign in as ${ADMIN}: ${session.status()}`)
  const { csrf_token: token } = (await session.json()) as { csrf_token: string }
  await own.put('/api/auth/me/preferences', { headers: { 'X-CSRF-Token': token }, data: { language: null, theme: null } })
  await own.dispose()
}
