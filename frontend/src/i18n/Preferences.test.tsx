import { QueryClient } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it } from 'vitest'

import { Providers } from '../Providers'
import { routes } from '../routes'
import { ADMIN_SESSION, FLEET, PORTAL, fakeApi, json } from '../test/fakeApi'
import { setLanguage } from '.'

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(
    <Providers queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </Providers>,
  )
}

/** The sign-in flow, recording what is saved in the account. */
function portal(account: { language?: string | null; theme?: string | null } = {}) {
  const saved: unknown[] = []
  fakeApi({
    'GET /api/auth/me': () => json({ detail: 'Not signed in' }, 401),
    'POST /api/auth/login': () => json({ ...ADMIN_SESSION, user: { ...ADMIN_SESSION.user, ...account } }),
    'PUT /api/auth/me/preferences': async (request) => {
      saved.push(await request.json())
      return json({ ...ADMIN_SESSION.user, ...account })
    },
    'GET /api/fleet': () => json(FLEET),
    'GET /api/portal': () => json(PORTAL),
  })
  return saved
}

async function signIn(username = 'admin') {
  const user = userEvent.setup()
  await user.type(await screen.findByLabelText(/Username|שם משתמש/), username)
  await user.type(screen.getByLabelText(/Password|סיסמה/), 'admin-dev-password')
  await user.click(screen.getByRole('button', { name: /Sign in|כניסה/ }))
  return user
}

describe('language and theme', () => {
  afterEach(() => {
    window.localStorage.clear()
    setLanguage('en')
    document.documentElement.dir = 'ltr'
  })

  it('takes the account’s choices at sign-in', async () => {
    const saved = portal({ language: 'he', theme: 'dark' })
    renderAt('/login')
    await signIn()
    expect(await screen.findByRole('heading', { name: /מבט על ה-clusters/ })).toBeInTheDocument()
    await waitFor(() => expect(document.documentElement.dir).toBe('rtl'))
    expect(document.documentElement.dataset.theme).toBe('dark')
    expect(saved).toEqual([]) // nothing to save: the account had them
  })

  it('keeps a choice made on the sign-in page in an account that has none', async () => {
    const saved = portal()
    renderAt('/login')
    const user = userEvent.setup()
    await user.click(await screen.findByText('עברית'))
    expect(await screen.findByRole('button', { name: /כניסה/ })).toBeInTheDocument()
    await signIn()
    await waitFor(() => expect(saved).toEqual([{ language: 'he', theme: null }]))
  })

  it('does not put what someone left on a shared browser into another account', async () => {
    window.localStorage.setItem('esm.language', 'he') // the previous person's choice
    const saved = portal()
    renderAt('/login')
    expect(await screen.findByRole('button', { name: /כניסה/ })).toBeInTheDocument() // the sign-in page follows it
    await signIn()
    expect(await screen.findByRole('heading', { name: 'Fleet overview' })).toBeInTheDocument() // the browser's
    expect(saved).toEqual([])
  })
})
