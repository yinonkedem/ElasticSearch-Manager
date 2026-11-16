import { QueryClient } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'

import { Providers } from '../../Providers'
import { routes } from '../../routes'
import { ADMIN_SESSION, PORTAL, fakeApi, json } from '../../test/fakeApi'

const SETTINGS = {
  enabled: true, urls: ['ldaps://dc01.example.local:636'], bind_dn: 'CN=svc-esm,OU=Service,DC=example,DC=local',
  user_base: 'DC=example,DC=local', user_filter: '(&(objectCategory=person)(objectClass=user)(sAMAccountName={username}))',
  username_attribute: 'sAMAccountName', display_name_attribute: 'displayName', email_attribute: 'mail',
  group_mode: 'nested', group_base: null, group_filter: '', ca_pem: null, tls_mode: 'strict', timeout: 10,
  role_mappings: [{ group: 'ES-DBA', role: 'admin' }], has_password: true,
}

describe('directory settings', () => {
  it('tests the settings with a user and shows what they would get', async () => {
    let sent: Record<string, unknown> = {}
    fakeApi({
      'GET /api/auth/me': () => json(ADMIN_SESSION),
      'GET /api/portal': () => json(PORTAL),
      'GET /api/admin/directory': () => json(SETTINGS),
      'POST /api/admin/directory/test': async (request) => {
        sent = (await request.json()) as Record<string, unknown>
        return json({
          ok: true,
          steps: [
            { name: 'Connect over LDAPS and sign in with the service account', ok: true, detail: null },
            { name: 'Find the user dana', ok: true, detail: 'CN=Dana Levi,OU=People,DC=example,DC=local' },
            { name: 'Portal access from the groups', ok: true, detail: 'roles developer; projects payments' },
          ],
          user: null,
          groups: [{ dn: 'CN=ES-Payments,OU=Groups,DC=example,DC=local', name: 'ES-Payments' }],
          roles: ['developer'],
          projects: ['payments'],
        })
      },
    })
    const router = createMemoryRouter(routes, { initialEntries: ['/admin/directory'] })
    render(
      <Providers queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RouterProvider router={router} />
      </Providers>,
    )
    expect(await screen.findByRole('heading', { name: 'Directory (AD)' })).toBeInTheDocument()
    expect(screen.getByText('A password is stored. Leave empty to keep it.')).toBeInTheDocument()
    const user = userEvent.setup()
    await user.type(screen.getByPlaceholderText('User name (optional)'), 'dana')
    await user.click(screen.getByRole('button', { name: 'Test' }))
    expect(await screen.findByText('Portal access from the groups')).toBeInTheDocument()
    expect(screen.getByText(/roles developer; projects payments/)).toBeInTheDocument()
    expect(screen.getByText('ES-Payments')).toBeInTheDocument()
    expect(sent).toMatchObject({ username: 'dana', settings: { urls: ['ldaps://dc01.example.local:636'] } })
  })
})
