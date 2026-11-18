import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'

import { Providers } from '../../Providers'
import { routes } from '../../routes'
import { ADMIN_SESSION, FLEET, PORTAL, fakeApi, json } from '../../test/fakeApi'
import { ActorCell } from './AuditTags'

function show(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(
    <Providers queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </Providers>,
  )
}

function change(id: number, summary: string, actor: Record<string, unknown> | null) {
  return {
    id, ts: '2026-11-17T10:00:00Z', cluster_id: 7, cluster: 'Prod A', environment: 'prod', kind: 'index.deleted',
    object_kind: 'index', object_name: summary, family_key: null, severity: 'warning', summary, details: {}, actor,
  }
}

const DELETE_BY_BOB = {
  status: 'found', match: 'name', user: 'dev-bob', key: 'user:dev-bob', type: 'user', ip: '172.19.0.1',
  automatic: false, via: null, at: '2026-11-17T09:59:12Z', action: 'indices:admin/delete',
  summary: 'dev-bob deleted index app-legacy-2026.11.07',
}

describe('who made each change', () => {
  it('says who, from where, and how sure', () => {
    render(
      <Providers queryClient={new QueryClient()}>
        <div>
          <ActorCell actor={DELETE_BY_BOB} />
          <ActorCell actor={{ status: 'ambiguous', match: 'time', candidates: ['dana', 'gal'] }} />
          <ActorCell actor={{ status: 'automatic', reason: 'rollover' }} />
          <ActorCell actor={{ status: 'not_found' }} />
          <ActorCell actor={null} />
        </div>
      </Providers>,
    )
    expect(screen.getByText('dev-bob')).toBeInTheDocument()
    expect(screen.getByText('from 172.19.0.1')).toBeInTheDocument()
    expect(screen.getByText('one of dana, gal')).toBeInTheDocument()
    expect(screen.getByText('Elasticsearch (rollover)')).toBeInTheDocument()
    expect(screen.getByText('not in the audit log')).toBeInTheDocument()
    expect(screen.getByText('–')).toBeInTheDocument()
  })

  it('opens what the author did from the change timeline', async () => {
    const user = userEvent.setup()
    fakeApi({
      'GET /api/auth/me': () => json(ADMIN_SESSION),
      'GET /api/portal': () => json(PORTAL),
      'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
      'GET /api/fleet': () => json(FLEET),
      'GET /api/audit/status': () =>
        json({ telemetry: true, sources: 1, clusters: [7], newest_event_at: '2026-11-17T10:00:00Z', problems: [] }),
      'GET /api/activity': () =>
        json({ events: [change(1, 'Index app-legacy-2026.11.07 deleted', DELETE_BY_BOB)], next_before: null }),
      'GET /api/projects': () => json([]),
      // The key travels encoded (user%3Adev-bob); the API decodes it.
      'GET /api/audit/principals/user%3Adev-bob': () =>
        json({
          configured: true, error: null, key: 'user:dev-bob', name: 'dev-bob', type: 'user', owner: null, project: null,
          seen: [
            {
              cluster_id: 7, cluster: 'Prod A', first_seen_at: '2026-11-12T10:00:00Z', last_seen_at: '2026-11-17T09:59:12Z',
              last_ip: '172.19.0.1', last_denied_at: null, last_failed_at: null, roles: ['superuser'], realm: 'default_native',
            },
          ],
          accounts: [], requests: 3, denied: 0, failed: 0,
          timeline: null, // charts draw on a canvas, which jsdom does not have
          actions: [{ action: 'indices:admin/delete', category: 'admin', requests: 3, denied: 0, failed: 0 }],
          targets: [], ips: [{ ip: '172.19.0.1', requests: 3, last_seen: '2026-11-17T09:59:12Z' }],
          events: [
            {
              id: 'e1', ts: '2026-11-17T09:59:12Z', cluster_id: 7, cluster: 'Prod A', environment: 'prod', kind: 'admin',
              outcome: 'success', category: 'admin', event_action: 'access_granted', action: 'indices:admin/delete',
              principal: { key: 'user:dev-bob', name: 'dev-bob', type: 'user' }, run_by: null, origin: { ip: '172.19.0.1' },
              indices: ['app-legacy-2026.11.07'], summary: 'dev-bob deleted index app-legacy-2026.11.07', change: null,
              automatic: false, url_path: null, method: null, opaque_id: null, request_id: 'r1',
            },
          ],
        }),
    })
    show('/activity')
    const row = await screen.findByRole('row', { name: /app-legacy-2026.11.07 deleted/ })
    await user.click(within(row).getByRole('button', { name: /dev-bob/ }))
    const drawer = await screen.findByRole('dialog')
    expect(await within(drawer).findByText('dev-bob deleted index app-legacy-2026.11.07')).toBeInTheDocument()
    expect(within(drawer).getByText('Where it was seen')).toBeInTheDocument()
    expect(within(drawer).getByText('superuser')).toBeInTheDocument()
  })
})
