import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'

import { Providers } from '../../Providers'
import { routes } from '../../routes'
import { ADMIN_SESSION, PORTAL, fakeApi, json } from '../../test/fakeApi'

const unused = { any: 0, search: 0, doc_values: 0, stored: 0, knn: 0 }

function index(name: string, hash: string, created: string) {
  return {
    uuid: `uuid-${name}`, name, data_stream: null, family_key: 'template:app-legacy', health: 'green', status: 'open',
    hidden: false, system: false, primaries: 1, replicas: 0, docs_count: 50, top_level_docs: null, store_bytes: 9000,
    pri_store_bytes: 9000, created_at_es: created, index_mode: 'standard', content: 'logs', ds_type: null, aliases: [],
    lifecycle: null, lifecycle_error: null, field_count: 6, fields_limit: 1000, mapping_hash: hash, indexing_rate: 0,
    search_rate: 0,
  }
}

/** The fields table (the summary above is a table too). */
function fieldsTable(): HTMLElement {
  const table = screen.getByRole('columnheader', { name: 'Origin' }).closest('table')
  if (!table) throw new Error('fields table not found')
  return table
}

const V1 = 'a'.repeat(64)
const V2 = 'b'.repeat(64)

const FAMILY = {
  id: 5, cluster_id: 7, cluster: 'Prod A', environment: 'prod', key: 'template:app-legacy', name: 'app-legacy-*',
  kind: 'template', pattern: 'app-legacy-*', template: 'app-legacy', index_count: 2, docs_count: 100, store_bytes: 18000,
  pri_store_bytes: 18000, shards: 2, index_mode: 'standard', content: 'logs', ds_type: null,
  newest_index: 'app-legacy-2026.11.16', oldest_created_at: '2026-11-15T00:00:00Z', newest_created_at: '2026-11-16T00:00:00Z',
  lifecycle_policy: null, lifecycle_errors: 0, mapping_variants: 2, max_field_count: 851, fields_limit: 1000, conflicts: 1,
  drift: { template: 'app-legacy', index: 'app-legacy-2026.11.16', template_fields: 2, dynamic: 2, dynamic_templates: 0 },
  field_usage_since: '2026-11-10T00:00:00Z', indexing_rate: 0, search_rate: 0,
  indices: [index('app-legacy-2026.11.16', V2, '2026-11-16T00:00:00Z'), index('app-legacy-2026.11.15', V1, '2026-11-15T00:00:00Z')],
  type_conflicts: { status: { long: ['app-legacy-2026.11.15'], text: ['app-legacy-2026.11.16'] } },
  template_summary: { name: 'app-legacy', kind: 'index_template', priority: 200 },
  newest_mapping: V2,
  fields: [
    { path: '@timestamp', type: 'date', params: {}, origin: 'template', usage: { ...unused, any: 4, doc_values: 4 }, conflict: false },
    { path: 'message', type: 'text', params: {}, origin: 'template', usage: { ...unused, any: 3, search: 3 }, conflict: false },
    { path: 'status', type: 'text', params: {}, origin: 'dynamic', usage: unused, conflict: true },
    { path: 'status.keyword', type: 'keyword', params: { ignore_above: 256 }, origin: 'dynamic', usage: unused, conflict: false },
  ],
  field_usage_at: '2026-11-16T10:00:00Z', versions: 2, disk_usage: { ok: false, optional: true },
  samples: { enabled: true, saved_account: null },
}

const HISTORY = {
  versions: [
    {
      number: 1, hash: V1, first_seen_at: '2026-11-16T09:00:00Z', last_seen_at: '2026-11-16T09:00:00Z',
      first_index: 'app-legacy-2026.11.15', first_index_created_at: '2026-11-15T00:00:00Z', field_count: 5, indices: 1,
      change: null, summary: null,
    },
    {
      number: 2, hash: V2, first_seen_at: '2026-11-16T09:00:00Z', last_seen_at: '2026-11-16T09:00:00Z',
      first_index: 'app-legacy-2026.11.16', first_index_created_at: '2026-11-16T00:00:00Z', field_count: 6, indices: 1,
      change: { added: [{ path: 'status.keyword', type: 'keyword' }], removed: [], retyped: [{ path: 'status', from: 'long', to: 'text' }], changed: [] },
      summary: '1 field(s) added: status.keyword; 1 type change(s): status long→text',
    },
  ],
  events: [],
}

const TEMPLATE = {
  template: {
    name: 'app-legacy', kind: 'index_template', index_patterns: ['app-legacy-*'], priority: 200, version: null,
    data_stream: false, meta: null, builtin: false, managed_by_esm: false, missing_components: [],
  },
  index: 'app-legacy-2026.11.16', components: [], fields: [{ path: '@timestamp', type: 'date', params: {} }, { path: 'message', type: 'text', params: {} }],
  dynamic: null, dynamic_templates: [], from_template: ['@timestamp', 'message'],
  dynamic_fields: [{ path: 'status', type: 'text' }, { path: 'status.keyword', type: 'keyword' }], elasticsearch_fields: [],
  differs: [], missing: [], summary: { template: 2, dynamic: 2, dynamic_templates: 0, elasticsearch: 0, differs: 0, missing: 0 },
}

function renderFamily(extra: Record<string, (request: Request) => Response | Promise<Response>> = {}) {
  fakeApi({
    ...extra,
    'GET /api/auth/me': () => json(ADMIN_SESSION),
    'GET /api/portal': () => json(PORTAL),
    'GET /api/catalog/families/5': () => json(FAMILY),
    'GET /api/catalog/families/5/history': () => json(HISTORY),
    'GET /api/catalog/families/5/template': () => json(TEMPLATE),
    'GET /api/catalog/families/5/disk-usage': () => json([]),
  })
  const router = createMemoryRouter(routes, { initialEntries: ['/catalog/families/5'] })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <Providers queryClient={queryClient}>
      <RouterProvider router={router} />
    </Providers>,
  )
}

describe('index pattern page', () => {
  it('warns about the field limit and conflicts, and filters fields added dynamically or not used', async () => {
    renderFamily()
    expect(await screen.findByRole('heading', { name: 'app-legacy-*' })).toBeInTheDocument()
    expect(screen.getByText('851 of 1,000 fields used (85%)')).toBeInTheDocument()
    expect(screen.getByText('1 field(s) have different types in different indices')).toBeInTheDocument()
    expect(
      screen.getByText('2 field(s) of the newest index were added by dynamic mapping, outside the template app-legacy'),
    ).toBeInTheDocument()

    const user = userEvent.setup()
    await user.click(screen.getByText('Added dynamically (2)'))
    expect(within(fieldsTable()).getByText('status.keyword')).toBeInTheDocument()
    expect(within(fieldsTable()).queryByText('message')).not.toBeInTheDocument()

    await user.click(screen.getByText('Not used (2)'))
    expect(within(fieldsTable()).queryByText('@timestamp')).not.toBeInTheDocument()
    expect(within(fieldsTable()).getAllByText('not used')).toHaveLength(2)
  })

  it('shows the mapping history and the template comparison', async () => {
    renderFamily()
    const user = userEvent.setup()
    await user.click(await screen.findByRole('tab', { name: 'History (2 versions)' }))
    expect(await screen.findByText('Version 2')).toBeInTheDocument()
    expect(screen.getByText('1 field(s) added: status.keyword; 1 type change(s): status long→text')).toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: 'Template' }))
    expect(await screen.findByText('Added by dynamic mapping (2)')).toBeInTheDocument()
    expect(screen.getByText('2 added by dynamic mapping')).toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: 'Disk usage' }))
    expect(await screen.findByText('Not enabled on this cluster')).toBeInTheDocument()
  })

  it('shows sample documents read with an account entered for this request only', async () => {
    let sent: Record<string, unknown> = {}
    renderFamily({
      'POST /api/catalog/families/5/samples': async (request) => {
        sent = (await request.json()) as Record<string, unknown>
        return json({
          index: 'app-legacy-2026.11.16',
          account: 'dana',
          documents: [{ index: 'app-legacy-2026.11.16', id: 'doc-1', source: { message: 'job done', password: '•••• hidden' } }],
          hidden_values: 1,
          sorted_by: '@timestamp',
          saved_account: null,
        })
      },
    })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('tab', { name: 'Sample documents' }))
    await user.type(await screen.findByLabelText('User'), 'dana')
    await user.type(screen.getByLabelText('Password'), 'her-own-password')
    await user.click(screen.getByRole('button', { name: 'Show documents' }))

    expect(await screen.findByText('doc-1')).toBeInTheDocument()
    expect(screen.getByText(/1 sensitive-looking value\(s\) hidden/)).toBeInTheDocument()
    expect(sent).toMatchObject({ size: 5, order: 'newest', remember: false, account: { username: 'dana', password: 'her-own-password' } })
    expect(screen.getByLabelText('Password')).toHaveValue('') // not kept after use
  })
})
