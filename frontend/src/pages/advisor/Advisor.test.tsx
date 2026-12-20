import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'

import { Providers } from '../../Providers'
import { routes } from '../../routes'
import { ADMIN_SESSION, FLEET, PORTAL, fakeApi, json } from '../../test/fakeApi'

const FINDING = {
  id: 9, rule: 'mapping.field_limit', rule_title: 'Close to the field limit', category: 'mappings', cluster_id: 7,
  cluster: 'Prod A', environment: 'prod', object_kind: 'family', object_key: 'idx:events-dynamic',
  family_key: 'idx:events-dynamic', family_id: 3, project_id: null, project: null, severity: 'critical',
  title: 'events-dynamic: 971 of 1,000 fields (97%)', detail: 'New fields are added by dynamic mapping until the limit.',
  evidence: { fields: 971, limit: 1000 }, fix: 'PUT events-dynamic/_mapping\n{\n  "dynamic": "false"\n}', fix_note: null,
  status: 'open', first_seen_at: '2026-11-18T07:00:00Z', last_seen_at: '2026-11-18T09:00:00Z', resolved_at: null,
  reopened: 0, status_by: null, status_at: null, status_note: null, suppressed_until: null,
}

function show(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(
    <Providers queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </Providers>,
  )
}

describe('advisor', () => {
  it('shows what is wrong, how to fix it, and lets an admin acknowledge it', async () => {
    const user = userEvent.setup()
    let status = 'open'
    const fetch = fakeApi({
      'GET /api/auth/me': () => json(ADMIN_SESSION),
      'GET /api/portal': () => json(PORTAL),
      'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
      'GET /api/fleet': () => json(FLEET),
      'GET /api/projects': () => json([]),
      'GET /api/advisor/summary': () =>
        json({ open: { critical: 1 }, categories: { mappings: 1 }, suppressed: 0, resolved_week: 2, last_run: { at: '2026-11-18T09:00:00Z', errors: [] }, collection: 'on_demand' }),
      'GET /api/advisor/findings': () => json([{ ...FINDING, status, status_by: status === 'open' ? null : 'admin' }]),
      'POST /api/advisor/findings/9/status': async (request) => {
        status = ((await request.json()) as { action: string }).action === 'acknowledge' ? 'acknowledged' : status
        return json({ ...FINDING, status })
      },
    })
    show('/advisor?finding=9')
    // A link from a notification opens its finding with the fix.
    expect(await screen.findByText('events-dynamic: 971 of 1,000 fields (97%)')).toBeInTheDocument()
    expect(await screen.findByText(/"dynamic": "false"/)).toBeInTheDocument()
    // On demand (the default) the checks run when an admin asks, not every 15 minutes.
    expect(screen.getByText(/when an admin presses Check now/)).toBeInTheDocument()
    expect(screen.queryByText(/Every 15 minutes/)).toBeNull()
    await user.click(screen.getByRole('button', { name: /Acknowledge$/ }))
    // The status column of its row (the open row below it repeats the title in its fix).
    const [row] = await screen.findAllByRole('row', { name: /events-dynamic: 971/ })
    expect(await within(row!).findByText('acknowledged')).toBeInTheDocument()
    expect(fetch.mock.calls.some(([input]) => String(input instanceof Request ? input.url : input).includes('/status'))).toBe(true)
  })
})
