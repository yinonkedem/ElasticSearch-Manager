import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'

import type { PortalLink } from '../../api/client'
import { portalHref, samePage } from '../../portal'
import { Providers } from '../../Providers'
import { routes } from '../../routes'
import { ADMIN_SESSION, ENVIRONMENTS, PORTAL, fakeApi, json } from '../../test/fakeApi'
import { portalAddressOk } from './PortalLinks'

const DEV: PortalLink = { name: 'Development', url: 'https://esm.dev.example.local', color: '#067647' }
const TEST: PortalLink = { name: 'Test', url: 'https://esm.test.example.local', color: '#b54708' }

function show(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(
    <Providers queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </Providers>,
  )
  return router
}

describe('the portals of the other environments', () => {
  it('open on the same kind of page: a section, never another portal’s ids', () => {
    expect(samePage('/')).toBe('/')
    expect(samePage('/clusters/7')).toBe('/')
    expect(samePage('/catalog/families/12')).toBe('/catalog')
    expect(samePage('/requests/34')).toBe('/requests')
    expect(samePage('/guides/send-logs')).toBe('/guides')
    expect(samePage('/admin/users')).toBe('/admin/users')
    expect(samePage('/help/getting-started')).toBe('/help/getting-started')
    expect(portalHref(DEV, '/projects/3')).toBe('https://esm.dev.example.local/projects')
    expect(portalHref({ ...DEV, url: 'https://gw.example.local/esm-dev' }, '/catalog')).toBe('https://gw.example.local/esm-dev/catalog')
    // This portal's own address is left out: the same list can go in every portal.
    expect(portalHref({ ...DEV, url: window.location.origin }, '/')).toBeNull()
    expect(portalAddressOk('https://esm.prod.example.local:8443')).toBe(true)
    for (const bad of ['ftp://x.local', 'esm.local', 'https://u:p@x.local', 'https://x.local/?a=1', 'https://x.local/#t', 'javascript:alert(1)']) {
      expect(portalAddressOk(bad)).toBe(false)
    }
  })

  it('show at the top of every page, each opening in a new tab', async () => {
    fakeApi({
      'GET /api/auth/me': () => json(ADMIN_SESSION),
      'GET /api/portal': () => json(PORTAL),
      'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
      'GET /api/system/portal-links': () => json([DEV, TEST, { name: 'Production', url: window.location.origin, color: '#b42318' }]),
    })
    show('/help/getting-started')
    const others = await screen.findByRole('navigation', { name: 'Other environments' })
    const links = within(others).getAllByRole('link')
    expect(links.map((link) => link.getAttribute('href'))).toEqual([
      'https://esm.dev.example.local/help/getting-started',
      'https://esm.test.example.local/help/getting-started',
    ])
    expect(links[0]).toHaveAttribute('target', '_blank')
    expect(links[0]).toHaveAttribute('rel', 'noopener noreferrer')
    expect(links[0]).toHaveAccessibleName('Development portal, in a new tab: https://esm.dev.example.local')
  })

  it('are listed by an admin on the Environments page', async () => {
    let saved: PortalLink[] = [DEV]
    const sent: unknown[] = []
    fakeApi({
      'GET /api/auth/me': () => json(ADMIN_SESSION),
      'GET /api/portal': () => json(PORTAL),
      'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
      'GET /api/environments': () => json(ENVIRONMENTS),
      'GET /api/system/portal-links': () => json(saved),
      'PUT /api/system/portal-links': async (request) => {
        const body = (await request.json()) as { links: PortalLink[] }
        sent.push(body)
        saved = body.links
        return json(saved)
      },
    })
    show('/admin/environments')
    const user = userEvent.setup()
    await screen.findByRole('heading', { name: 'Portals of the other environments' })
    expect(await screen.findByRole('link', { name: 'https://esm.dev.example.local' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Add a portal/ }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText('Name'), 'Test')
    const address = within(dialog).getByLabelText('Address')
    await user.clear(address)
    await user.type(address, 'ftp://esm.test.example.local')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(await within(dialog).findByText('A web address, for example https://esm.prod.example.local')).toBeInTheDocument()
    await user.clear(address)
    await user.type(address, 'https://esm.dev.example.local/')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(await within(dialog).findByText('This address is in the list already')).toBeInTheDocument()
    await user.clear(address)
    await user.type(address, 'https://esm.test.example.local')
    await user.click(within(dialog).getByRole('button', { name: 'Save' }))
    expect(await screen.findByRole('link', { name: 'https://esm.test.example.local' })).toBeInTheDocument()
    expect(sent).toEqual([{ links: [DEV, { name: 'Test', url: 'https://esm.test.example.local', color: null }] }])

    // The order is the admin's: Test goes first.
    await user.click(screen.getAllByRole('button', { name: 'Move up' })[1] as HTMLElement)
    await expect.poll(() => saved.map((link) => link.name)).toEqual(['Test', 'Development'])
  })
})
