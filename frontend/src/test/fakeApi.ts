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

/** /api/fleet: environments with their clusters (none registered yet). */
export const FLEET = ENVIRONMENTS.map((env) => ({ ...env, clusters: [] }))
