import { QueryClient } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'

import { Providers } from '../Providers'
import { routes } from '../routes'
import { ADMIN_SESSION, FLEET, PORTAL, fakeApi, json } from '../test/fakeApi'

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <Providers queryClient={queryClient}>
      <RouterProvider router={router} />
    </Providers>,
  )
  return router
}

const signedOut = { 'GET /api/auth/me': () => json({ detail: 'Not signed in' }, 401) }

describe('sign-in', () => {
  it('sends signed-out visitors to the sign-in page', async () => {
    fakeApi(signedOut)
    const router = renderAt('/catalog')
    expect(await screen.findByRole('button', { name: 'Sign in' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/login')
  })

  it('shows the server message when sign-in fails', async () => {
    fakeApi({ ...signedOut, 'POST /api/auth/login': () => json({ detail: 'Wrong username or password' }, 401) })
    renderAt('/login')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Username'), 'admin')
    await user.type(screen.getByLabelText('Password'), 'wrong')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Wrong username or password')).toBeInTheDocument()
  })

  it('signs in and returns to the page the visitor asked for', async () => {
    fakeApi({
      ...signedOut,
      'POST /api/auth/login': () => json(ADMIN_SESSION),
      'GET /api/fleet': () => json(FLEET),
      'GET /api/portal': () => json(PORTAL),
    })
    const router = renderAt('/')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Username'), 'admin')
    await user.type(screen.getByLabelText('Password'), 'admin-dev-password')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))

    expect(await screen.findByRole('heading', { name: 'Fleet overview' })).toBeInTheDocument()
    expect(await screen.findByText('Prod A')).toBeInTheDocument()
    // Only environments with clusters are listed, and the portal says which environment it serves.
    expect(screen.queryByRole('heading', { name: 'Development' })).not.toBeInTheDocument()
    expect(screen.getByTitle('This portal shows the Production environment')).toBeInTheDocument()
    expect(document.title).toBe('ES Manager · Production')
    expect(router.state.location.pathname).toBe('/')
  })

  it('hides admin pages from non-admins', async () => {
    fakeApi({
      'GET /api/auth/me': () => json({ ...ADMIN_SESSION, user: { ...ADMIN_SESSION.user, roles: ['viewer'] } }),
    })
    renderAt('/admin/users')
    expect(await screen.findByText('Not allowed')).toBeInTheDocument()
    expect(screen.queryByRole('menuitem', { name: /Admin/ })).not.toBeInTheDocument()
  })
})
