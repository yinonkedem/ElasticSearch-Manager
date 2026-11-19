import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it } from 'vitest'

import { forgetAllAccounts } from '../../auth/applyAccount'
import { Providers } from '../../Providers'
import { routes } from '../../routes'
import { ADMIN_SESSION, FLEET, PORTAL, fakeApi, json } from '../../test/fakeApi'

const LIKE_ROLE = {
  slug: 'ad-group-like-role', builtin: true, name: 'Access for an AD group, like an existing role',
  description: 'Copies the privileges of an existing role.', updated_at: null, updated_by: null,
  fields: [
    { key: 'source', label: 'Copy the privileges of', kind: 'role', required: true, default: null, help: null, options: [] },
    { key: 'role', label: 'New role', kind: 'name', required: true, default: null, help: null, options: [] },
    { key: 'patterns', label: 'Index patterns', kind: 'patterns', required: true, default: null, help: null, options: [] },
    { key: 'group', label: 'AD group', kind: 'group', required: true, default: null, help: null, options: [] },
  ],
  steps: [
    { title: 'Role {{role}}, like {{source}}, for {{patterns}}', kind: 'copy_role', method: 'PUT', path: '', body: null, source: '{{source}}', name: '{{role}}', patterns: '{{patterns}}' },
    { title: 'Role mapping: {{group}} gets {{role}}', kind: 'request', method: 'PUT', path: '_security/role_mapping/{{role}}', body: {}, source: null, name: null, patterns: null },
  ],
}

function steps(action: string, result?: string) {
  return [
    { number: 1, title: 'Role orders-readers, like sales-readers, for orders-*,orders-archive-*', method: 'PUT', path: '_security/role/orders-readers', body: {}, action, changed: [], current: null, reason: null, response: null, result: result ?? null, result_detail: null },
    { number: 2, title: 'Role mapping: CN=ES-Orders,DC=local gets orders-readers', method: 'PUT', path: '_security/role_mapping/orders-readers', body: {}, action, changed: [], current: null, reason: null, response: null, result: result ?? null, result_detail: null },
  ]
}

describe('automations', () => {
  afterEach(() => forgetAllAccounts())

  it('gives an AD group access like an existing role: dry run, then apply with an account kept in the tab', async () => {
    const sent: Record<string, unknown>[] = []
    fakeApi({
      'GET /api/auth/me': () => json(ADMIN_SESSION),
      'GET /api/portal': () => json(PORTAL),
      'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
      'GET /api/fleet': () => json(FLEET),
      'GET /api/automations/ad-group-like-role': () => json(LIKE_ROLE),
      'GET /api/automations/roles': () => json(['sales-readers', 'superuser']),
      'POST /api/automations/ad-group-like-role/check': async (request) => {
        sent.push((await request.json()) as Record<string, unknown>)
        return json({ steps: steps('create') })
      },
      'POST /api/automations/ad-group-like-role/apply': async (request) => {
        sent.push((await request.json()) as Record<string, unknown>)
        return json({ run_id: 1, status: 'applied', steps: steps('create', 'done'), keys: [] })
      },
    })
    const router = createMemoryRouter(routes, { initialEntries: ['/admin/automations/ad-group-like-role'] })
    render(
      <Providers queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <RouterProvider router={router} />
      </Providers>,
    )
    const user = userEvent.setup()
    expect(await screen.findByRole('heading', { name: 'Access for an AD group, like an existing role' })).toBeInTheDocument()
    await screen.findByText('Prod A · Production') // the only cluster is chosen
    await user.type(screen.getByLabelText('Copy the privileges of'), 'sales-readers')
    await user.type(screen.getByLabelText('New role'), 'orders-readers')
    await user.type(screen.getByLabelText('Index patterns'), 'orders-*,orders-archive-*,')
    await user.type(screen.getByLabelText('AD group'), 'CN=ES-Orders,DC=local')
    expect(screen.getByRole('button', { name: /Apply…/ })).toBeDisabled() // a dry run comes first
    await user.click(screen.getByRole('button', { name: /Dry run/ }))
    expect(await screen.findByText('2 to create, 0 to update, 0 unchanged')).toBeInTheDocument()
    expect(sent[0]).toEqual({
      cluster_id: 7,
      values: { source: 'sales-readers', role: 'orders-readers', patterns: 'orders-*,orders-archive-*', group: 'CN=ES-Orders,DC=local' },
    })

    await user.click(screen.getByRole('button', { name: /Apply…/ }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('User name'), 'es-admin')
    await user.type(within(dialog).getByLabelText('Password'), 'admin-pass')
    expect(within(dialog).getByRole('checkbox', { name: /Keep it in this tab for 30 minutes/ })).toBeChecked()
    await user.click(within(dialog).getByRole('button', { name: 'Apply' }))
    expect(await screen.findByText('Applied on Prod A · Production')).toBeInTheDocument()
    expect(sent[1]).toMatchObject({ cluster_id: 7, account: { username: 'es-admin', password: 'admin-pass' } })

    // The next run in this tab does not ask again.
    await user.clear(screen.getByLabelText('New role'))
    await user.type(screen.getByLabelText('New role'), 'orders-readers-2')
    await user.click(screen.getByRole('button', { name: /Dry run/ }))
    await screen.findByText('2 to create, 0 to update, 0 unchanged')
    await user.click(screen.getByRole('button', { name: /Apply…/ }))
    expect(await screen.findByText(/Applies with es-admin, kept in this tab until/)).toBeInTheDocument()
  })
})
