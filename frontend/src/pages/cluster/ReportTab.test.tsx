import { QueryClient } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import type { ClusterReport, ClusterScan } from '../../api/client'
import { Providers } from '../../Providers'
import { ADMIN_SESSION, fakeApi, json } from '../../test/fakeApi'
import { ReportTab } from './ReportTab'

// jsdom has no canvas: the charts are drawn in the browser tests.
vi.mock('../../components/PeriodBarChart', () => ({ PeriodBarChart: () => null }))
vi.mock('../../components/TimeSeriesChart', () => ({ TimeSeriesChart: () => null }))

const GB = 1024 ** 3
const member = (index: string, store: number) => ({
  index, health: 'green', status: 'open', pri: 1, rep: 1, shards: 2, docs: 100, store_bytes: store,
  pri_store_bytes: store / 2, created: '2026-11-01 08:00', month: '2026-11', month_src: 'name',
})
const group = (pattern: string, system: string, subsystem: string, granularity: string, store: number, extra = {}) => ({
  pattern, system, subsystem, granularity, index_count: 1, pri_shards: 1, rep_shards: 1, total_shards: 2, docs: 100,
  store_bytes: store, pri_store_bytes: store / 2, avg_index_bytes: store, avg_pri_index_bytes: store / 2,
  avg_pri_shard_bytes: store / 2, max_index_bytes: store, pct: 0, health: 'green', health_counts: { green: 1 },
  closed: 0, replicas: [1], first: `${pattern}-1`, last: `${pattern}-1`, first_created: '2026-11-01 08:00',
  last_created: '2026-11-01 08:00', owners: [], unowned: 1, members: [member(`${pattern}-1`, store)], ...extra,
})
const ORDERS = { id: 4, name: 'Orders', slug: 'orders' }
const REPORT: ClusterReport = {
  meta: {
    cluster_name: 'Prod A', es_version: '8.19.3', source: 'ES Manager · Production', generated: '2026-11-22 10:00:00',
    timezone: 'UTC', include_system: false, separators: '-_', explicit_patterns: [], projects: true,
    history_source: 'portal', history_note: null,
  },
  totals: {
    index_count: 3, pri_shards: 3, rep_shards: 3, total_shards: 6, docs: 300, store_bytes: 6 * GB,
    pri_store_bytes: 3 * GB, patterns: 3, systems: 2, avg_index_bytes: 2 * GB,
  },
  groups: [
    group('logs-orders.events-prod', 'orders', 'events', 'data stream', 3 * GB, { owners: [ORDERS], unowned: 0, pct: 50 }),
    group('orders-customers*', 'orders', 'customers', 'no date', 2 * GB, { owners: [ORDERS], unowned: 0, pct: 33.3 }),
    group('app-legacy*', 'app', 'legacy', 'daily', 1 * GB, { pct: 16.7 }),
  ],
  systems: [
    { system: 'orders', patterns: ['logs-orders.events-prod', 'orders-customers*'], pattern_count: 2, index_count: 2,
      pri_shards: 2, rep_shards: 2, total_shards: 4, docs: 200, store_bytes: 5 * GB, pri_store_bytes: 2.5 * GB,
      avg_index_bytes: 2.5 * GB, pct: 83.3, owners: [ORDERS], unowned: 0 },
    { system: 'app', patterns: ['app-legacy*'], pattern_count: 1, index_count: 1, pri_shards: 1, rep_shards: 1,
      total_shards: 2, docs: 100, store_bytes: GB, pri_store_bytes: GB / 2, avg_index_bytes: GB, pct: 16.7,
      owners: [], unowned: 1 },
  ],
  timeline: {
    months: [
      { period: '2026-10', store_bytes: 2 * GB, pri_store_bytes: GB, index_count: 1, docs: 1, partial: false,
        by_system: { orders: { s: 2 * GB, p: GB, n: 1 } }, cumulative_bytes: 2 * GB, change_pct: null },
      { period: '2026-11', store_bytes: 4 * GB, pri_store_bytes: 2 * GB, index_count: 2, docs: 2, partial: true,
        by_system: { orders: { s: 3 * GB, p: 1.5 * GB, n: 1 }, app: { s: GB, p: GB / 2, n: 1 } },
        cumulative_bytes: 6 * GB, change_pct: null },
    ],
    years: [],
    undated: { index_count: 0, store_bytes: 0 },
    sources: { name: 2, created: 1 },
  },
  history: [
    { time: '2026-11-20 00:00:00', store_bytes: 5 * GB, index_count: null },
    { time: '2026-11-21 00:00:00', store_bytes: 5.5 * GB, index_count: null },
    { time: '2026-11-22 00:00:00', store_bytes: 6 * GB, index_count: null },
  ],
  cluster: {
    status: 'green', nodes: 3, data_nodes: 2, active_primary_shards: 3, active_shards: 6, relocating_shards: 0,
    initializing_shards: 0, unassigned_shards: 0, active_shards_percent: 100,
    disk_nodes: [{ node: 'es-1', host: 'h1', ip: '', shards: 3, indices_bytes: 3 * GB, used_bytes: 400 * GB,
      avail_bytes: 600 * GB, total_bytes: 1000 * GB, limit_bytes: 850 * GB, limit_pct: 85, percent: 40 }],
    disk_total: 1000 * GB, disk_used: 400 * GB, headroom_bytes: 450 * GB,
    watermark: { kind: 'ratio', pct: 85, free_bytes: null, headroom_bytes: 200 * GB, explicit: false },
    growth_per_day: GB, growth_method: 'measured', growth_basis: 30, runway_days: 450, warnings: [],
  },
  links: [
    { system: 'orders', rule_id: 7, rule_project_id: 4, rule_project: 'Orders', suggest_project_id: null, suggest_project: null },
    { system: 'app', rule_id: null, rule_project_id: null, rule_project: null, suggest_project_id: null, suggest_project: null },
  ],
  collected_at: '2026-11-22T09:58:00Z',
}
const scan = (status: ClusterScan['status'], extra: Partial<ClusterScan> = {}): ClusterScan => ({
  id: 3, cluster_id: 2, status, requested_by: 'admin', requested_at: '2026-11-22T10:00:00Z', started_at: null,
  finished_at: status === 'done' ? '2026-11-22T10:00:20Z' : null, jobs: {}, error: null, ...extra,
})

function show(routes: Parameters<typeof fakeApi>[0]) {
  fakeApi({ 'GET /api/auth/me': () => json(ADMIN_SESSION), ...routes })
  const router = createMemoryRouter([{ path: '/', element: <ReportTab clusterId={2} /> }])
  render(
    <Providers queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </Providers>,
  )
}

describe('the cluster report', () => {
  it('shows systems, patterns and their projects, and lists the indices of a pattern', async () => {
    show({
      'GET /api/clusters/2/report': () => json(REPORT),
      'GET /api/clusters/2/scans/latest': () => json(null),
    })
    expect(await screen.findByText('From what ES Manager collected', { exact: false })).toBeInTheDocument()
    expect(screen.getByText('450 days')).toBeInTheDocument() // until the low watermark, measured
    expect(screen.getByText('85%, or 200 GB free on large disks')).toBeInTheDocument()
    const table = document.querySelector<HTMLElement>('[data-tour="report-patterns"]')!
    expect(within(table).getByText('2 patterns')).toBeInTheDocument() // the orders system and its two patterns
    expect(within(table).getByText('system rule')).toBeInTheDocument()
    const user = userEvent.setup()
    await user.click(within(table).getByText('app-legacy*'))
    const drawer = await screen.findByRole('dialog')
    expect(within(drawer).getByText('app-legacy*-1')).toBeInTheDocument()
    expect(within(drawer).getByText('System app')).toBeInTheDocument()
  })

  it('scans now and shows the cluster as it is after the scan', async () => {
    let latest: ClusterScan | null = null
    let reports = 0
    show({
      'GET /api/clusters/2/report': () => {
        reports += 1
        return json(REPORT)
      },
      'GET /api/clusters/2/scans/latest': () => json(latest),
      'POST /api/clusters/2/scans': () => {
        latest = scan('requested')
        return json(latest, 201)
      },
    })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /Scan now/ }))
    expect(await screen.findByRole('button', { name: /Scanning/ })).toBeInTheDocument()
    latest = scan('done')
    expect(await screen.findByText('Scan finished: the report shows the cluster as it is now.', {}, { timeout: 5000 })).toBeInTheDocument()
    await waitFor(() => expect(reports).toBeGreaterThan(1))
    expect(screen.getByText('Last scan', { exact: false })).toBeInTheDocument()
  })

  it('an admin gives an unowned system to a new project of the same name', async () => {
    const calls: string[] = []
    show({
      'GET /api/clusters/2/report': () => json(REPORT),
      'GET /api/clusters/2/scans/latest': () => json(null),
      'GET /api/projects': () => json([]),
      'POST /api/projects': async (request) => {
        calls.push(`project ${JSON.stringify(await request.json())}`)
        return json({ id: 9, slug: 'app', name: 'app' }, 201)
      },
      'POST /api/projects/9/rules': async (request) => {
        calls.push(`rule ${JSON.stringify(await request.json())}`)
        return json({ id: 1, kind: 'system', pattern: 'app', owns: 1 }, 201)
      },
    })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /Link/ }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText('Give system app to a project')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('radio', { name: 'A new project named app' }))
    await user.click(within(dialog).getByRole('button', { name: 'Give it' }))
    await waitFor(() => expect(calls).toHaveLength(2))
    expect(calls[0]).toBe('project {"slug":"app","name":"app"}')
    expect(JSON.parse(calls[1]!.slice(5))).toMatchObject({ kind: 'system', pattern: 'app' })
  })
})
