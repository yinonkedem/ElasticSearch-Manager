import { QueryClient } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'

import { Providers } from '../../Providers'
import { routes } from '../../routes'
import { ADMIN_SESSION, PORTAL, fakeApi, json } from '../../test/fakeApi'

const PROJECT = {
  id: 3, slug: 'payments', name: 'Payments API', description: 'Card payments', team: 'Payments', criticality: 'critical',
  classification: 'confidential', contacts: [{ role: 'lead', name: 'Dana' }], aliases: ['pay'], patterns: 1, indices: 4,
  docs: 4503, store_bytes: 326_000, indexing_rate: 0.2, search_rate: 0, members: 1,
}

const UNOWNED = [
  {
    id: 11, cluster_id: 7, cluster: 'Prod A', environment: 'prod', key: 'template:app-legacy', name: 'app-legacy-*',
    kind: 'template', pattern: 'app-legacy-*', template: 'app-legacy', index_count: 12, docs_count: 590, store_bytes: 124_000,
    pri_store_bytes: 124_000, shards: 12, index_mode: 'standard', content: 'logs', ds_type: null, newest_index: null,
    oldest_created_at: null, newest_created_at: null, lifecycle_policy: null, lifecycle_errors: 0, mapping_variants: 3,
    max_field_count: 14, fields_limit: 1000, conflicts: 1, drift: null, field_usage_since: null, indexing_rate: 0,
    search_rate: 0, project_id: null, project: null, owner_source: null, owner_detail: null, meta_project: null,
    meta_source: null,
    suggestions: [{ project_id: 3, project: 'payments', reasons: ['role payments_writer may write to it'], score: 0.8 }],
  },
]

function renderAt(path: string, routesMap: Record<string, (request: Request) => Response | Promise<Response>>) {
  fakeApi({ 'GET /api/portal': () => json(PORTAL), ...routesMap })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <Providers queryClient={queryClient}>
      <RouterProvider router={router} />
    </Providers>,
  )
  return router
}

describe('projects', () => {
  it('lists projects, and lets an admin give an unowned pattern to its likely owner', async () => {
    let assigned: unknown = null
    renderAt('/projects?tab=unowned', {
      'GET /api/auth/me': () => json(ADMIN_SESSION),
      'GET /api/projects': () => json([PROJECT]),
      'GET /api/ownership/unowned': () => json(assigned ? [] : UNOWNED),
      'PUT /api/catalog/families/11/owner': async (request) => {
        assigned = await request.json()
        return json({ project_id: 3, project: 'payments', owner_source: 'assigned', owner_detail: 'assigned by an admin' })
      },
    })
    expect(await screen.findByText('app-legacy-*')).toBeInTheDocument()
    expect(screen.getByText('role payments_writer may write to it')).toBeInTheDocument()
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Assign' }))
    expect(await screen.findByText('Every index pattern has an owner.')).toBeInTheDocument()
    expect(assigned).toEqual({ project_id: 3 })

    await user.click(screen.getByRole('tab', { name: 'Projects' }))
    expect(await screen.findByText('Payments API')).toBeInTheDocument()
    expect(screen.getByText('Dana')).toBeInTheDocument()
  })

  it("starts developers on their own projects, with nothing else in the menu", async () => {
    const developer = { ...ADMIN_SESSION, user: { ...ADMIN_SESSION.user, username: 'alice', display_name: 'Alice', roles: ['developer'] } }
    renderAt('/', {
      'GET /api/auth/me': () => json(developer),
      'GET /api/me/projects': () => json([PROJECT]),
    })
    expect(await screen.findByRole('heading', { name: 'My projects' })).toBeInTheDocument()
    expect(await screen.findByText('Payments API')).toBeInTheDocument()
    expect(screen.getByText(/1 index pattern\(s\) · 4 indices/)).toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: /Fleet/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: /Data catalog/ })).not.toBeInTheDocument()
  })
})
