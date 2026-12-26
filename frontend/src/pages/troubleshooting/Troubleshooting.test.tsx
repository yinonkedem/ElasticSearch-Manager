import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import type { TroubleFound, TroubleReport } from '../../api/client'
import { Providers } from '../../Providers'
import { routes } from '../../routes'
import { ADMIN_SESSION, FLEET, PORTAL, fakeApi, json } from '../../test/fakeApi'
import { CATEGORIES, TROUBLES } from '../../troubleshooting/articles'
import { applyLink } from './shared'

// The backend's topics (esm/troubleshooting.py TOPICS): one article each, in both languages.
const TOPICS = [
  'node-down', 'cluster-red-yellow', 'disk-full', 'heap-memory', 'high-cpu', 'rejected-requests',
  'lifecycle-errors', 'too-many-fields', 'too-many-shards', 'snapshots-failing', 'cluster-unreachable',
]

const base = { rule_title: '', environment: 'Production', fix_note: null, evidence: {}, scan: 'indices', scanned_at: '2026-12-26T10:00:00Z' }
const BLOCKED: TroubleFound = {
  ...base, rule: 'resilience.read_only', cluster_id: 7, cluster: 'Prod A', severity: 'critical',
  title: 'Prod A: 1 index(es) blocked for writes', detail: 'logs-1 (read_only_allow_delete).',
  fix: 'PUT logs-1/_settings\n{\n  "index.blocks.read_only_allow_delete": null\n}',
  apply: { automation: 'remove-disk-block', name: 'Remove the disk write block from indices', values: { indices: 'logs-1,logs-2' } },
  server: null,
}
const GONE: TroubleFound = {
  ...base, rule: 'nodes.missing', cluster_id: 7, cluster: 'Prod A', severity: 'critical',
  title: 'Prod A: node es-03 is not in the cluster', detail: 'A Nodes scan saw it leave.', fix: 'GET _cat/nodes?v',
  apply: null, server: { node: 'es-03', host: 'es-03.example.local', ip: '10.0.0.3' },
}

function report(found: Record<string, TroubleFound[]>): TroubleReport {
  return {
    checked_at: '2026-12-26T10:05:00Z',
    topics: TOPICS.map((key) => ({ key, scan: key === 'node-down' ? 'nodes' : 'indices', rules: [], found: found[key] ?? [] })),
  }
}

function show(path: string, routesFor: Parameters<typeof fakeApi>[0] = {}) {
  fakeApi({
    'GET /api/auth/me': () => json(ADMIN_SESSION),
    'GET /api/portal': () => json(PORTAL),
    'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
    'GET /api/fleet': () => json(FLEET),
    'GET /api/troubleshooting': () => json(report({ 'disk-full': [BLOCKED], 'node-down': [GONE] })),
    'GET /api/guides': () => json([{ slug: 'our-vip', title: 'Our VIP is down', summary: 'F5 steps', audience: 'everyone', category: null, tags: ['troubleshooting'], version: 1, updated_at: null, updated_by: null }]),
    'GET /api/runbooks': () => json({ runbooks: [], files: [], uses: {} }),
    ...routesFor,
  })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(
    <Providers queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </Providers>,
  )
  return router
}

describe('the troubleshooting articles', () => {
  it('has every topic in English and Hebrew, in a known category, with links that lead somewhere', () => {
    for (const key of TOPICS) {
      for (const language of ['en', 'he']) {
        const article = TROUBLES.find((a) => a.slug === key && a.language === language)
        expect(article, `${key}.${language}.md`).toBeDefined()
        expect(CATEGORIES.map((c) => c.key)).toContain(article?.category)
        expect(article?.summary).not.toBe('')
      }
    }
    for (const article of TROUBLES) {
      for (const [, slug] of article.body.matchAll(/\]\(\/troubleshooting\/([a-z0-9-]+)\)/g)) {
        expect(TOPICS, `${article.slug}.${article.language} links to ${slug}`).toContain(slug)
      }
    }
  })
})

describe('the troubleshooting page', () => {
  it('says what the last scans found, and lists the team’s own entries', async () => {
    show('/troubleshooting')
    const found = await screen.findByText('Found now in the last scans')
    const alert = found.closest('[role="alert"]') as HTMLElement
    expect(within(alert).getByRole('link', { name: 'Disk full: indices blocked for writes' })).toBeInTheDocument()
    expect(within(alert).getByRole('link', { name: "A node's service stopped" })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Nodes and servers' })).toBeInTheDocument()
    expect(await screen.findByRole('link', { name: 'Our VIP is down' })).toHaveAttribute('href', '/guides/our-vip')
    await userEvent.setup().type(screen.getByPlaceholderText('Search the problems'), 'fielddata')
    expect(screen.getByText('Heap pressure and circuit breakers')).toBeInTheDocument()
    expect(screen.queryByText('Snapshots failing')).toBeNull()
  })

  it('shows a node that left with the commands for its server', async () => {
    show('/troubleshooting/node-down')
    expect(await screen.findByText('Prod A: node es-03 is not in the cluster')).toBeInTheDocument()
    expect(screen.getByText('On the server es-03.example.local (10.0.0.3), as root:')).toBeInTheDocument()
    expect(screen.getAllByText(/systemctl start elasticsearch/).length).toBeGreaterThan(0)
    expect(screen.getByRole('heading', { name: 'Quick recovery' })).toBeInTheDocument()
  })

  it('opens the fix as an automation with the cluster and the indices filled in', async () => {
    expect(applyLink(BLOCKED)).toBe('/admin/automations/remove-disk-block?cluster=7&v.indices=logs-1%2Clogs-2')
    const automation = {
      slug: 'remove-disk-block', builtin: true, name: 'Remove the disk write block from indices', description: null,
      updated_at: null, updated_by: null,
      fields: [{ key: 'indices', label: 'Indices', kind: 'patterns', required: true, default: null, help: null, options: [] }],
      steps: [{ title: 'Remove the disk block from {{indices}}', kind: 'request', method: 'PUT', path: '{{indices}}/_settings', body: {}, source: null, name: null, patterns: null }],
    }
    const sent: unknown[] = []
    const router = show('/troubleshooting/disk-full', {
      'GET /api/automations/remove-disk-block': () => json(automation),
      'POST /api/automations/remove-disk-block/check': async (request) => {
        sent.push(await request.json())
        return json({ steps: [] })
      },
    })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /Apply: Remove the disk write block from indices/ }))
    expect(await screen.findByRole('heading', { name: 'Remove the disk write block from indices' })).toBeInTheDocument()
    expect(router.state.location.search).toBe('?cluster=7&v.indices=logs-1%2Clogs-2')
    await user.click(screen.getByRole('button', { name: /Dry run/ }))
    await vi.waitFor(() => expect(sent).toEqual([{ cluster_id: 7, values: { indices: 'logs-1,logs-2' } }]))
  })
})
