import { vi } from 'vitest'

type Handler = (request: Request) => Response | Promise<Response>

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

/** Replaces fetch with routes keyed by "METHOD /path"; unknown routes answer 404. Returns the spy. */
export function fakeApi(routes: Record<string, Handler>) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const request = input instanceof Request ? input : new Request(String(input))
    const handler = routes[`${request.method} ${new URL(request.url).pathname}`]
    return handler ? handler(request) : json({ detail: 'Not Found' }, 404)
  })
}

export const ADMIN_SESSION = {
  user: { id: 1, username: 'admin', display_name: 'Administrator', email: null, source: 'local', roles: ['admin'] },
  csrf_token: 'csrf-test-token',
}

export const ENVIRONMENTS = [
  { id: 1, slug: 'prod', name: 'Production', is_production: true, sort_order: 10 },
  { id: 2, slug: 'test', name: 'Test', is_production: false, sort_order: 20 },
  { id: 3, slug: 'dev', name: 'Development', is_production: false, sort_order: 30 },
]

export const PORTAL = { name: 'Production', environment: 'prod', color: '#b42318' }

const CLUSTER = {
  id: 7, slug: 'prod-a', name: 'Prod A', environment: 'prod', collector: 'central', enabled: true, status: 'ok',
  status_message: null, health: 'green', version: '9.5.6', license_type: 'platinum', license_expires_at: null,
  last_seen_at: new Date().toISOString(), tls_mode: 'strict', nodes: 3, data_nodes: 3, active_shards: 40,
  unassigned_shards: 0, pending_tasks: 0, indices: 12, docs: 120000, store_bytes: 5_000_000_000, disk_pct_max: 41,
  heap_pct_max: 52, cpu_pct_max: 7, indexing_rate: 120, search_rate: 4,
}

/** /api/fleet: a production portal with one cluster; test and dev are empty there. */
export const FLEET = ENVIRONMENTS.map((env) => ({ ...env, clusters: env.slug === 'prod' ? [CLUSTER] : [] }))
