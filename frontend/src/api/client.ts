import createClient, { type Middleware } from 'openapi-fetch'

import type { components, paths } from './schema'

export type User = components['schemas']['UserOut']
export type AdminUser = components['schemas']['UserAdminOut']
export type Environment = components['schemas']['EnvironmentOut']
export type Role = 'admin' | 'viewer' | 'developer'

const UNSAFE_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE'])

let csrfToken: string | null = null
let onUnauthorized: (() => void) | null = null

/** The server issues a CSRF token with the session; every state-changing request must echo it. */
export function setCsrfToken(token: string | null): void {
  csrfToken = token
}

/** Called when the session has expired or was revoked (any 401 outside the auth endpoints). */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler
}

const sessionMiddleware: Middleware = {
  onRequest({ request }) {
    if (csrfToken && UNSAFE_METHODS.has(request.method)) {
      request.headers.set('X-CSRF-Token', csrfToken)
    }
    return request
  },
  onResponse({ request, response }) {
    if (response.status === 401 && !new URL(request.url).pathname.startsWith('/api/auth/')) {
      onUnauthorized?.()
    }
    return response
  },
}

export const api = createClient<paths>({
  baseUrl: window.location.origin,
  credentials: 'same-origin',
  // Resolve fetch at call time (not import time) so tests can intercept it.
  fetch: (request) => globalThis.fetch(request),
})
api.use(sessionMiddleware)

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

/** Turns FastAPI error bodies ({detail: "..."} or validation lists) into one readable sentence. */
export function errorMessage(error: unknown, response: Response): string {
  if (error && typeof error === 'object' && 'detail' in error) {
    const { detail } = error as { detail: unknown }
    if (typeof detail === 'string') return detail
    if (Array.isArray(detail)) {
      return detail
        .map((item) => (item && typeof item === 'object' && 'msg' in item ? String(item.msg) : String(item)))
        .join('; ')
    }
  }
  return response.statusText || `Request failed (${response.status})`
}

/** Returns the response data, or throws ApiError carrying the server's message. */
export function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (!result.response.ok) {
    throw new ApiError(result.response.status, errorMessage(result.error, result.response))
  }
  return result.data as T
}
