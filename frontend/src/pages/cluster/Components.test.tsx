import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'

import type { ClusterComponents, ClusterScan } from '../../api/client'
import { Providers } from '../../Providers'
import { ADMIN_SESSION, fakeApi, json } from '../../test/fakeApi'
import { ComponentsTab } from './ComponentsTab'
import { ScanBar } from './ScanBar'

const scan = (status: ClusterScan['status'], kinds: string[], extra: Partial<ClusterScan> = {}): ClusterScan => ({
  id: 3, cluster_id: 2, status, kinds, requested_by: 'admin', requested_at: '2026-12-17T10:00:00Z', started_at: null,
  finished_at: status === 'done' ? '2026-12-17T10:00:20Z' : null, jobs: {}, error: null, ...extra,
})

const COMPONENTS: ClusterComponents = {
  scanned_at: '2026-12-17T10:00:00Z',
  servers: [
    {
      name: 'es-01', ip: '10.0.0.21', os: 'Red Hat Enterprise Linux 9.4 (Plow)',
      node: { name: 'es-01', version: '8.19.2', roles: ['data_hot', 'master'], left: false },
      components: [{ kind: 'metricbeat', version: '8.19.2', how: 'sends data', last: '2026-12-17T09:59:00Z', detail: null }],
    },
    {
      name: null, ip: '10.0.0.30', os: null, node: null,
      components: [{ kind: 'logstash', version: '8.19.2', how: 'connects', last: '2026-12-17T09:59:00Z', detail: 'es-01' }],
    },
  ],
  other_connections: [
    { ip: '10.0.0.9', kind: 'other', agent: 'python-requests/2.32', version: null, nodes: ['es-01'], requests: 3, last: null, open: false },
  ],
  names: { beats: { filebeat: ['8.19.2'] }, monitoring: ['logstash'], logstash_indices: 0, agent_streams: 2, kibana: true, fleet: false },
  activity_ok: false,
  activity_since: 'now-1h',
  inference: [
    { id: 'nomic', kind: 'embedding', task: 'text_embedding', service: 'openai', model: 'nomic-embed-text', url: 'http://10.0.0.50:8000/v1/embeddings', built_in: false },
    { id: '.elser-2-elasticsearch', kind: 'embedding', task: 'sparse_embedding', service: 'elasticsearch', model: '.elser_model_2', url: null, built_in: true },
  ],
  models: [],
  errors: { activity: { status: 403, reason: 'not_granted' }, models: { status: 400, reason: 'no handler' } },
}

function show(element: ReactNode, routes: Parameters<typeof fakeApi>[0]) {
  const spy = fakeApi({ 'GET /api/auth/me': () => json(ADMIN_SESSION), ...routes })
  const router = createMemoryRouter([{ path: '/', element }])
  render(
    <Providers queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </Providers>,
  )
  return spy
}

describe('scans on demand', () => {
  it('has a button for each part, and asks only for that part', async () => {
    let latest: ClusterScan | null = null
    const asked: unknown[] = []
    show(<ScanBar clusterId={2} collection="on_demand" />, {
      'GET /api/clusters/2/scans/latest': () => json(latest),
      'GET /api/clusters/2/scans': () => json([scan('done', ['health'])]),
      'POST /api/clusters/2/scans': async (request) => {
        asked.push(await request.json())
        latest = scan('running', ['components'])
        return json(latest, 201)
      },
    })
    expect(await screen.findByText(/only when you scan it/)).toBeInTheDocument()
    for (const name of ['Health', 'Nodes', 'Indices', 'Templates and settings', 'Security', 'Components', 'Field usage', 'Audit logs', 'Scan everything']) {
      expect(screen.getByRole('button', { name: new RegExp(name) })).toBeInTheDocument()
    }
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: 'Components' }))
    expect(asked).toEqual([{ kinds: ['components'] }])
    // One scan at a time: the other buttons wait.
    expect(await screen.findByText('Scanning, one part after another…')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Health' })).toBeDisabled()
    expect(screen.getByRole('button', { name: /Scan everything/ })).toBeDisabled()
  })
})

describe('a scan that ends', () => {
  it('is announced once, also with the components tab open', async () => {
    let latest: ClusterScan | null = scan('running', ['components'])
    show(
      <>
        <ScanBar clusterId={2} collection="on_demand" />
        <ComponentsTab clusterId={2} />
      </>,
      {
        'GET /api/clusters/2/scans/latest': () => json(latest),
        'GET /api/clusters/2/scans': () => json([]),
        'GET /api/clusters/2/components': () => json(COMPONENTS),
      },
    )
    expect(await screen.findByText('Scanning, one part after another…')).toBeInTheDocument()
    latest = scan('done', ['components'])
    expect(await screen.findByText('Scan finished: the page shows the cluster as it is now.', {}, { timeout: 5000 })).toBeInTheDocument()
    expect(screen.getAllByText('Scan finished: the page shows the cluster as it is now.')).toHaveLength(1)
  })
})

describe('servers and components', () => {
  it('shows each server with what runs on it, the LLMs, and what is not shown and why', async () => {
    show(<ComponentsTab clusterId={2} />, {
      'GET /api/clusters/2/scans/latest': () => json(null),
      'GET /api/clusters/2/components': () => json(COMPONENTS),
    })
    const node = (await screen.findByText('es-01', { selector: 'strong' })).closest('tr') as HTMLElement
    expect(within(node).getByText('Red Hat Enterprise Linux 9.4 (Plow)')).toBeInTheDocument()
    expect(within(node).getByText('node 8.19.2')).toBeInTheDocument()
    expect(within(node).getByText('Metricbeat 8.19.2')).toBeInTheDocument()
    const logstash = screen.getByText('10.0.0.30', { selector: 'strong' }).closest('tr') as HTMLElement
    expect(within(logstash).getByText('Logstash 8.19.2')).toBeInTheDocument()
    // Beats counted in the data need the optional role: the page says so.
    expect(screen.getByText('Which servers send data with which Beat is not shown')).toBeInTheDocument()
    expect(screen.getByText('http://10.0.0.50:8000/v1/embeddings')).toBeInTheDocument()
    expect(screen.getByText(/Elasticsearch's own endpoints/)).toHaveTextContent('.elser-2-elasticsearch')
    expect(screen.getByText('Machine learning is off or not licensed on this cluster.')).toBeInTheDocument()
    expect(screen.getByText('Filebeat 8.19.2')).toBeInTheDocument()
    expect(screen.getByText('python-requests/2.32')).toBeInTheDocument()
  })
})
