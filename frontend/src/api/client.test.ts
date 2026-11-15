import { afterEach, describe, expect, it } from 'vitest'

import { fakeApi, json } from '../test/fakeApi'
import { api, ApiError, errorMessage, setCsrfToken, unwrap } from './client'

describe('api client', () => {
  afterEach(() => setCsrfToken(null))

  it('sends the CSRF token on state-changing requests only', async () => {
    const fetchSpy = fakeApi({
      'GET /api/environments': () => json([]),
      'POST /api/auth/logout': () => new Response(null, { status: 204 }),
    })
    setCsrfToken('token-123')

    await api.GET('/api/environments')
    await api.POST('/api/auth/logout')

    const [get, post] = fetchSpy.mock.calls.map(([request]) => request as Request)
    expect(get?.headers.get('X-CSRF-Token')).toBeNull()
    expect(post?.headers.get('X-CSRF-Token')).toBe('token-123')
  })

  it('unwrap throws ApiError with the server message', async () => {
    fakeApi({ 'GET /api/environments': () => json({ detail: 'Not signed in' }, 401) })
    const result = await api.GET('/api/environments')
    expect(() => unwrap(result)).toThrow(ApiError)
    expect(() => unwrap(result)).toThrow('Not signed in')
  })

  it('joins FastAPI validation errors into one sentence', () => {
    const detail = [{ msg: 'Field required' }, { msg: 'String too short' }]
    expect(errorMessage({ detail }, new Response(null, { status: 422 }))).toBe('Field required; String too short')
  })
})

describe('chart helpers', () => {
  it('bridges a single missing sample but keeps real gaps', async () => {
    const { bridgeShortGaps } = await import('../components/TimeSeriesChart')
    expect(bridgeShortGaps([1, null, 3])).toEqual([1, 2, 3])
    expect(bridgeShortGaps([1, null, null, 4])).toEqual([1, null, null, 4])
    expect(bridgeShortGaps([null, 2, null])).toEqual([null, 2, null])
  })

  it('formats small rates readably', async () => {
    const { rate } = await import('../utils/format')
    expect([rate(0), rate(0.004), rate(0.25), rate(3.21), rate(1500)]).toEqual(['0 /s', '0.004 /s', '0.25 /s', '3.2 /s', '1,500 /s'])
  })
})
