import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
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
const COUNTS = { to_review: 1, waiting_on_me: 0 }

function show(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(
    <Providers queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </Providers>,
  )
}

const REQUEST = {
  id: 5, number: 'REQ-2026-0005', status: 'in_review', title: 'Orders service', project_slug: 'orders',
  project_id: null, requested_by: 'dana', datasets: 1, target_cluster: null, created_at: '2026-11-17T08:00:00Z',
  updated_at: null, submitted_at: '2026-11-17T08:05:00Z', target_cluster_id: null, decided_at: null,
  decided_by: null, missing: [], can_edit: false, plan: null,
  overrides: { datasets: {}, key_expiration_days: 365, template_priority: 500 },
  activity: [{ id: 1, kind: 'status', username: 'dana', body: null, from_status: 'draft', to_status: 'submitted', created_at: '2026-11-17T08:05:00Z' }],
  form: {
    version: 1,
    project: { slug: 'orders', name: 'Orders', contacts: [{ role: 'lead', name: 'Dana' }], directory_groups: [], criticality: 'medium', classification: 'internal', personal_data: false },
    datasets: [{ name: 'events', use_case: 'logs', fields: [{ path: 'message', type: 'match_only_text', use: 'search', dimension: false }], docs_per_day: 1000000, retention_days: 14, updates: false, ingest: 'application' }],
    access: { writer_key: true, reader_key: false, kibana: true, reader_groups: [] },
  },
}
const SIZING = {
  raw_gb_per_day: 1, primary_gb_per_day: 0.4, storage_factor: 0.4, primary_gb: 7.2, total_gb: 14.4, disk_gb: 19.2,
  primaries: 1, replicas: 1, rollover_max_age: '7d', rollover_max_primary_size: '50gb', shards: 6, notes: [],
}
const SETUP = {
  dataset: 'events', kind: 'data_stream', name: 'logs-orders.events-prod', first_index: null, template: 'orders.events',
  patterns: ['logs-orders.events-prod'], index_mode: 'logsdb', dynamic: 'true', mapping: { properties: {} },
  settings: { 'index.mode': 'logsdb' }, lifecycle_policy: 'orders.events-lifecycle', lifecycle: { phases: {} },
  pipeline_name: null, pipeline: null, sizing: SIZING, notes: ['logsdb: log data sorted and compressed.'],
}
const FITS = [
  { cluster_id: 7, cluster: 'Prod A', level: 'good', disk_needed_gb: 19.2, free_disk_gb: 900, shards_needed: 6, shard_headroom: 2000, reasons: [] },
  { cluster_id: 8, cluster: 'Prod B', level: 'tight', disk_needed_gb: 19.2, free_disk_gb: 30, shards_needed: 6, shard_headroom: 50, reasons: [] },
]

describe('requests', () => {
  it('fills in the fields of a dataset from an example document', async () => {
    let inferred: Record<string, unknown> = {}
    fakeApi({
      'GET /api/auth/me': () => json(DEVELOPER_SESSION),
      'GET /api/portal': () => json(PORTAL),
      'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
      'POST /api/onboarding/infer': async (request) => {
        inferred = (await request.json()) as Record<string, unknown>
        return json({
          fields: [
            { path: '@timestamp', type: 'date', use: 'filter', dimension: false, dims: null },
            { path: 'message', type: 'match_only_text', use: 'search', dimension: false, dims: null },
          ],
          avg_doc_bytes: 61,
        })
      },
    })
    show('/requests/new?step=1')
    expect(await screen.findByRole('heading', { name: 'New request' })).toBeInTheDocument()
    const user = userEvent.setup()
    const sample = screen.getByLabelText('One example document (JSON)')
    await user.click(sample)
    await user.paste('{"@timestamp": "2026-11-17T10:00:00Z", "message": "order paid"}')
    await user.click(screen.getByRole('button', { name: /Fill in the fields from the example/ }))
    expect(await screen.findByDisplayValue('message')).toBeInTheDocument()
    const names = screen.getAllByLabelText('Field name').map((input) => (input as HTMLInputElement).value)
    expect(names).toEqual(['@timestamp', 'message'])
    expect(screen.getAllByText('match_only_text').length).toBeGreaterThan(0)
    expect(screen.getByDisplayValue('61')).toBeInTheDocument()
    expect(inferred).toMatchObject({ use_case: 'logs', sample: expect.stringContaining('order paid') as string })
  })

  it('lets the DBA pick a cluster by capacity and approve', async () => {
    let approved: Record<string, unknown> = {}
    fakeApi({
      'GET /api/auth/me': () => json(ADMIN_SESSION),
      'GET /api/portal': () => json(PORTAL),
      'GET /api/requests/counts': () => json(COUNTS),
      'GET /api/requests/5': () => json(REQUEST),
      'POST /api/requests/5/recommendation': () =>
        json({ cluster_id: 7, cluster: 'Prod A', version: '9.5.6', license: 'platinum', synthetic_source: false, disk_gb: 19.2, shards: 6, setups: [SETUP], fits: FITS }),
      'POST /api/requests/5/approve': async (request) => {
        approved = (await request.json()) as Record<string, unknown>
        return json({ ...REQUEST, status: 'approved', target_cluster_id: 8 })
      },
    })
    show('/requests/5?tab=recommendation')
    expect(await screen.findByRole('heading', { name: 'Orders service' })).toBeInTheDocument()
    expect(await screen.findByText('logs-orders.events-prod')).toBeInTheDocument()
    expect(screen.getByText(/stored _source/)).toBeInTheDocument()
    const user = userEvent.setup()
    const prodB = screen.getByRole('row', { name: /Prod B/ })
    expect(within(prodB).getByText('tight')).toBeInTheDocument()
    await user.click(within(prodB).getByRole('radio'))
    await user.click(screen.getByRole('button', { name: /Approve/ }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox'), 'Prod B has room for it')
    await user.click(within(dialog).getByRole('button', { name: 'Approve' }))
    await screen.findByText(/approved: the setup plan is ready/)
    expect(approved).toMatchObject({ target_cluster_id: 8, comment: 'Prod B has room for it', overrides: { key_expiration_days: 365 } })
  })
})
