import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'

import { Providers } from '../../Providers'
import { routes } from '../../routes'
import { PORTAL, fakeApi, json } from '../../test/fakeApi'

const DEVELOPER_SESSION = {
  user: { id: 2, username: 'dana', display_name: 'Dana', email: null, source: 'ldap', roles: ['developer'] },
  csrf_token: 'csrf-test-token',
}

function show(path: string) {
  fakeApi({
    'GET /api/auth/me': () => json(DEVELOPER_SESSION),
    'GET /api/portal': () => json(PORTAL),
    'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
    'GET /api/me/projects': () => json([]),
  })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(
    <Providers queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </Providers>,
  )
  return router
}

describe('help', () => {
  it('shows a team the articles for teams, and opens one with its tour', async () => {
    const router = show('/help')
    expect(await screen.findByRole('heading', { name: 'For teams' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'For the DBA team' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Review and set up requests' })).toBeNull()
    const user = userEvent.setup()
    await user.click(screen.getByRole('link', { name: 'Ask for Elasticsearch' }))
    expect(await screen.findByRole('heading', { name: 'The four steps' })).toBeInTheDocument()
    await user.click(screen.getAllByRole('button', { name: /Show me on the page/ })[0] as HTMLElement)
    expect(router.state.location.pathname).toBe('/requests/new')
    expect(router.state.location.search).toBe('?tour=request')
    expect(await screen.findByText('Four steps')).toBeInTheDocument() // the tour of the form starts
  })

  it('walks a team through the portal, step by step', async () => {
    const router = show('/?tour=welcome')
    expect(await screen.findByText('The menu')).toBeInTheDocument()
    const user = userEvent.setup()
    await user.click(within(document.querySelector<HTMLElement>('.ant-tour') as HTMLElement).getByRole('button', { name: 'Next' }))
    expect(await screen.findByText(/Ask for Elasticsearch here/)).toBeInTheDocument()
    const tour = document.querySelector<HTMLElement>('.ant-tour')
    expect(tour).not.toBeNull()
    await user.click(within(tour as HTMLElement).getByRole('button', { name: 'Close' }))
    expect(router.state.location.search).toBe('') // closed: the address forgets the tour
  })
})
