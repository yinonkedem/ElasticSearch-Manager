import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it } from 'vitest'

import { Providers } from '../../Providers'
import { routes } from '../../routes'
import { ADMIN_SESSION, PORTAL, fakeApi, json } from '../../test/fakeApi'

const DEVELOPER_SESSION = {
  user: { id: 2, username: 'dana', display_name: 'Dana', email: null, source: 'ldap', roles: ['developer'] },
  csrf_token: 'csrf-test-token',
}
const LOGSTASH = {
  id: 1, slug: 'send-logs-with-logstash', title: 'Send logs with Logstash', summary: 'Firewall first', audience: 'everyone',
  category: 'Ingest', tags: ['logstash'], version: 3, updated_at: '2026-11-18T10:00:00Z', updated_by: 'yinon',
  body: '## Before you start\n\n- [ ] FW ticket\n- [ ] Pipeline in Kibana\n\n## Steps\n\n1. Open the FW\n2. Create the pipeline',
}

function show(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(
    <Providers queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </Providers>,
  )
  return router
}

describe('guides', () => {
  afterEach(() => localStorage.clear())

  it('a developer reads a guide and ticks its checklist, kept in the browser', async () => {
    const { body: _, ...summary } = LOGSTASH
    fakeApi({
      'GET /api/auth/me': () => json(DEVELOPER_SESSION),
      'GET /api/portal': () => json(PORTAL),
      'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
      'GET /api/guides': () => json([summary]),
      'GET /api/guides/categories': () => json(['Ingest']),
      'GET /api/guides/send-logs-with-logstash': () => json(LOGSTASH),
    })
    show('/guides')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('link', { name: 'Send logs with Logstash' }))
    expect(await screen.findByRole('heading', { name: 'Before you start' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Edit/ })).toBeNull() // developers read only
    expect(screen.getByText('0 of 2 steps done')).toBeInTheDocument()
    await user.click(screen.getByRole('checkbox', { name: 'FW ticket' }))
    expect(screen.getByText('1 of 2 steps done')).toBeInTheDocument()
    expect(JSON.parse(localStorage.getItem('esm.checklist.send-logs-with-logstash') ?? '[]')).toEqual([0])
  })

  it('a guide made from a Word document offers the document; an admin may remove it', async () => {
    let removed = false
    const file = { id: 9, filename: 'Logstash guide.docx', content_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', size: 48_000, created_at: '2026-11-22T08:00:00Z', created_by: 'yinon' }
    fakeApi({
      'GET /api/auth/me': () => json(ADMIN_SESSION),
      'GET /api/portal': () => json(PORTAL),
      'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
      'GET /api/guides/send-logs-with-logstash': () => json({ ...LOGSTASH, files: removed ? [] : [file] }),
      'DELETE /api/guides/send-logs-with-logstash/files/9': () => {
        removed = true
        return new Response(null, { status: 204 })
      },
    })
    show('/guides/send-logs-with-logstash')
    const link = await screen.findByRole('link', { name: /Logstash guide\.docx/ })
    expect(link).toHaveAttribute('href', '/api/guides/send-logs-with-logstash/files/9')
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Remove the file Logstash guide.docx?' }))
    await user.click(await screen.findByRole('button', { name: 'Remove' }))
    expect(await screen.findByRole('heading', { name: 'Before you start' })).toBeInTheDocument()
    await expect.poll(() => screen.queryByRole('link', { name: /Logstash guide\.docx/ })).toBeNull()
    expect(removed).toBe(true)
  })

  it('an admin writes a runbook and sees it as readers will', async () => {
    let sent: Record<string, unknown> = {}
    fakeApi({
      'GET /api/auth/me': () => json(ADMIN_SESSION),
      'GET /api/portal': () => json(PORTAL),
      'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
      'GET /api/guides/categories': () => json(['Ingest']),
      'POST /api/guides': async (request) => {
        sent = (await request.json()) as Record<string, unknown>
        return json({ ...LOGSTASH, ...sent, slug: 'deploy-a-cluster', id: 2, version: 1 }, 201)
      },
      'GET /api/guides/deploy-a-cluster': () => json({ ...LOGSTASH, ...sent, slug: 'deploy-a-cluster', id: 2, version: 1 }),
    })
    const router = show('/guides/new')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Title'), 'Deploy a cluster')
    await user.click(screen.getByRole('radio', { name: 'DBA team only (a runbook)' }))
    await user.click(screen.getByText('Markdown', { exact: true }))
    expect(localStorage.getItem('esm.guide-editor')).toBe('markdown') // the choice is remembered
    const text = screen.getByRole('textbox', { name: 'Text (Markdown)' })
    await user.clear(text)
    await user.type(text, '## Prepare the nodes{enter}{enter}Run `sysctl -w vm.max_map_count=262144`')
    expect(await screen.findByRole('heading', { name: 'Prepare the nodes' })).toBeInTheDocument() // the preview
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await screen.findByText('DBA team only')
    expect(sent).toMatchObject({ title: 'Deploy a cluster', audience: 'team', version: null })
    expect(sent.body).toContain('vm.max_map_count')
    expect(router.state.location.pathname).toBe('/guides/deploy-a-cluster')
  })

  it('an admin writes in the visual editor: the page as readers see it, kept as Markdown', async () => {
    let sent: Record<string, unknown> = {}
    fakeApi({
      'GET /api/auth/me': () => json(ADMIN_SESSION),
      'GET /api/portal': () => json(PORTAL),
      'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
      'GET /api/guides/categories': () => json(['Ingest']),
      'POST /api/guides': async (request) => {
        sent = (await request.json()) as Record<string, unknown>
        return json({ ...LOGSTASH, ...sent, slug: 'check-a-cluster', id: 3, version: 1 }, 201)
      },
      'GET /api/guides/check-a-cluster': () => json({ ...LOGSTASH, ...sent, slug: 'check-a-cluster', id: 3, version: 1 }),
    })
    show('/guides/new')
    const user = userEvent.setup()
    await user.type(await screen.findByLabelText('Title'), 'Check a cluster')
    // The visual editor is the first choice: the new guide's outline shows as headings, no Markdown signs.
    const page = screen.getByRole('textbox', { name: 'Text of the guide' })
    expect(within(page).getByRole('heading', { name: 'Before you start' })).toBeInTheDocument()
    expect(page.textContent).not.toContain('##')
    await user.click(screen.getByRole('button', { name: 'Table' }))
    expect(page.querySelector('table')).not.toBeNull()
    await user.click(screen.getByRole('button', { name: 'Save' }))
    await screen.findByRole('heading', { name: 'Check a cluster' })
    expect(sent.body).toMatch(/## Before you start/)
    expect(sent.body).toMatch(/\| --- \| --- \|/)
  })

  it('a guide the visual editor would write differently opens in Markdown', async () => {
    const odd = { ...LOGSTASH, body: 'Open Discover:\n\n*see https://kibana.local/a>b*' }
    fakeApi({
      'GET /api/auth/me': () => json(ADMIN_SESSION),
      'GET /api/portal': () => json(PORTAL),
      'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
      'GET /api/guides/categories': () => json(['Ingest']),
      'GET /api/guides/send-logs-with-logstash': () => json(odd),
    })
    show('/guides/send-logs-with-logstash/edit')
    expect(await screen.findByRole('textbox', { name: 'Text (Markdown)' })).toHaveValue(odd.body)
    expect(screen.getByText('This guide opened in Markdown')).toBeInTheDocument()
    expect(screen.getByText(/from: “see https:\/\/kibana.local\/a>b”/)).toBeInTheDocument()
  })
})
