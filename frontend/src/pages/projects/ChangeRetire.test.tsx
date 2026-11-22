import { QueryClient } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'

import { Providers } from '../../Providers'
import { routes } from '../../routes'
import { ADMIN_SESSION, PORTAL, fakeApi, json } from '../../test/fakeApi'

const DEVELOPER_SESSION = {
  user: { id: 2, username: 'dana', display_name: 'Dana', email: null, source: 'ldap', roles: ['developer'] },
  csrf_token: 'csrf-test-token',
}
const PROJECT = {
  id: 3, slug: 'orders', name: 'Orders service', description: null, team: 'Checkout', criticality: 'medium',
  classification: 'internal', contacts: [], aliases: [], directory_groups: [], patterns: 1, indices: 2, docs: 1000,
  store_bytes: 50_000, indexing_rate: 1, search_rate: 0, members: 1, retired_at: null,
  families: [], people: [{ user_id: 2, username: 'dana', display_name: 'Dana', roles: ['developer'], role: 'owner', source: 'manual' }],
  rules: [], credentials: [], events: [],
}
const FORM = {
  version: 1,
  project: { slug: 'orders', name: 'Orders service', contacts: [{ role: 'lead', name: 'Dana' }], directory_groups: [], criticality: 'medium', classification: 'internal', personal_data: false },
  datasets: [{ name: 'events', use_case: 'logs', fields: [{ path: 'message', type: 'match_only_text', use: 'search', dimension: false }], docs_per_day: 1000000, retention_days: 30, updates: false, ingest: 'application' }],
  access: { writer_key: true, reader_key: false, kibana: true, reader_groups: [], new_keys: false },
}
const CHANGE = {
  id: 42, number: 'REQ-2026-0042', kind: 'change', status: 'draft', title: 'Change to orders', project_slug: 'orders',
  project_id: 3, requested_by: 'dana', datasets: 1, target_cluster: 'Prod A', created_at: '2026-11-22T08:00:00Z',
  updated_at: null, submitted_at: null, target_cluster_id: 7, decided_at: null, decided_by: null, missing: [],
  can_edit: true, plan: null, overrides: { datasets: {}, key_expiration_days: 365, template_priority: 500 },
  activity: [], form: FORM, base_number: 'REQ-2026-0005', locked_datasets: ['events'], project_retired: false,
  changes: [
    { scope: 'dataset', key: 'field', change: 'added', dataset: 'events', before: null, after: 'order.channel: keyword, filter' },
    { scope: 'dataset', key: 'retention_days', change: 'changed', dataset: 'events', before: 14, after: 30 },
  ],
}

function show(path: string, session: unknown, routesMap: Record<string, (request: Request) => Response | Promise<Response>>) {
  fakeApi({
    'GET /api/auth/me': () => json(session),
    'GET /api/portal': () => json(PORTAL),
    'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
    ...routesMap,
  })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(
    <Providers queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </Providers>,
  )
  return router
}

describe('change and retire requests', () => {
  it('someone in the project asks for a change: it starts from the setup, and set-up datasets stay', async () => {
    let asked: unknown = null
    const router = show('/projects/3', DEVELOPER_SESSION, {
      'GET /api/projects/3': () => json(PROJECT),
      'GET /api/advisor/projects/3': () => json([]),
      'POST /api/projects/3/requests': async (request) => {
        asked = await request.json()
        return json(CHANGE, 201)
      },
      'GET /api/requests/42': () => json(CHANGE),
    })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /Ask for a change/ }))
    expect(asked).toEqual({ kind: 'change' })
    expect(await screen.findByText('A change to orders')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/requests/42/edit')
    // The project's short name, and the name of the dataset already set up, stay as they are.
    for (const input of screen.getAllByPlaceholderText('orders')) expect(input).toBeDisabled()
  })

  it('a change request shows what changes', async () => {
    show('/requests/42', DEVELOPER_SESSION, { 'GET /api/requests/42': () => json({ ...CHANGE, can_edit: false, status: 'submitted' }) })
    expect(await screen.findByText('What changes')).toBeInTheDocument()
    expect(screen.getByText('order.channel: keyword, filter')).toBeInTheDocument()
    expect(screen.getByText('Keep for (days)')).toBeInTheDocument()
    expect(screen.getByText('starts from REQ-2026-0005', { exact: false })).toBeInTheDocument()
  })

  it('an admin reads a retired project’s report, with the delete script to review', async () => {
    show('/projects/3/report', ADMIN_SESSION, {
      'GET /api/advisor/projects/3': () => json([]),
      'GET /api/projects/3/report': () =>
        json({
          id: 3, slug: 'orders', name: 'Orders service', team: 'Checkout', description: null, criticality: 'medium',
          classification: 'internal', contacts: [], directory_groups: [], members: 2, retired_at: '2026-11-22T09:00:00Z',
          retired_by: 'admin', generated_at: '2026-11-22T10:00:00Z', docs: 1000, size: 50_000, indices: 2,
          indexing_rate: 0, search_rate: 0, newest_document: null, can_delete_script: true,
          requests: [{ id: 5, number: 'REQ-2026-0005', kind: 'new', status: 'active', title: 'Orders', created_at: '2026-11-17T08:00:00Z', decided_at: null }],
          clusters: [
            {
              id: 7, name: 'Prod A', environment: 'Production', docs: 1000, size: 50_000, indices: 2,
              patterns: [{ id: 11, name: 'logs-orders.events-prod', pattern: 'logs-orders.events-prod', kind: 'data_stream', index_mode: 'logsdb', indices: 2, docs: 1000, size: 50_000, primary_size: 25_000, oldest: null, newest: null, template: 'orders.events', lifecycle_policy: 'orders.events-lifecycle', lifecycle_errors: 0, indexing_rate: 0, search_rate: 0, owned_because: 'named in _meta', index_list: [] }],
              data_streams: [],
              objects: [{ kind: 'index_template', name: 'orders.events', why: 'made by ES Manager for the project', managed: true, detail: null }],
            },
          ],
        }),
    })
    expect(await screen.findByText('Report: Orders service')).toBeInTheDocument()
    expect(screen.getByText('logs-orders.events-prod')).toBeInTheDocument()
    expect(screen.getByText('made by ES Manager')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Delete script/ })).toBeInTheDocument()
  })
})
