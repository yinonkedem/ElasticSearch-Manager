import { useQuery } from '@tanstack/react-query'
import { Alert, Card, Empty, Flex, Select, Skeleton, Statistic, Table, Tag, Tooltip, Typography } from 'antd'
import { useMemo, useState } from 'react'
import { Link } from 'react-router'

import { type AuditPrincipalRow, type AuditTargetRow, type AuditTimeline, api, unwrap } from '../../api/client'
import { ChartCard, type RangeName, RangeSelect } from '../../components/TimeSeriesChart'
import { INK, SERIES } from '../../theme/viz'
import { ago, count } from '../../utils/format'
import { useProjects } from '../projects/ProjectsPage'
import { CATEGORY, CATEGORY_ORDER, PrincipalLabel, RefusedCount } from './AuditTags'
import { t } from '../../i18n'

/** The timeline as chart series: all requests per bucket, and the refused or failed ones. */
export function timelineSeries(timeline: AuditTimeline) {
  const requests = timeline.timestamps.map((_, i) =>
    Object.values(timeline.series).reduce((sum, values) => sum + (values[i] ?? 0), 0),
  )
  return { timestamps: timeline.timestamps, series: { requests, refused: timeline.refused } }
}

interface Filters {
  cluster_id?: number
  environment?: string
  project_id?: number
  category?: string
  outcome?: string
}

function CategoryBars({ rows, total }: { rows: { category: string; requests: number; denied: number; failed: number }[]; total: number }) {
  const sorted = [...rows].sort((a, b) => CATEGORY_ORDER.indexOf(a.category) - CATEGORY_ORDER.indexOf(b.category))
  return (
    <Flex vertical gap={8}>
      {sorted.map((row) => {
        const share = total ? (row.requests / total) * 100 : 0
        return (
          <div key={row.category}>
            <Flex justify="space-between" align="baseline" gap={8}>
              <Typography.Text>{t(CATEGORY[row.category] ?? row.category)}</Typography.Text>
              <Flex gap={6} align="baseline">
                <Typography.Text strong>{count(row.requests)}</Typography.Text>
                {row.denied + row.failed > 0 && <RefusedCount value={row.denied + row.failed} failed={row.denied === 0} />}
              </Flex>
            </Flex>
            <div aria-hidden style={{ height: 6, background: INK.grid, borderRadius: 3 }}>
              <div style={{ width: `${Math.max(share, 0.5)}%`, height: 6, background: SERIES[0], borderRadius: 3 }} />
            </div>
          </div>
        )
      })}
    </Flex>
  )
}

/** Requests per user and API key, the data they use, and when anything was refused. */
export function WhoTab({ onPrincipal }: { onPrincipal: (key: string) => void }) {
  const [range, setRange] = useState<RangeName>('24h')
  const [filters, setFilters] = useState<Filters>({})
  const set = (patch: Partial<Filters>) => setFilters((current) => ({ ...current, ...patch }))
  const fleet = useQuery({ queryKey: ['fleet'], queryFn: async () => unwrap(await api.GET('/api/fleet')) })
  const projects = useProjects()
  const summary = useQuery({
    queryKey: ['audit-summary', range, filters],
    queryFn: async () => unwrap(await api.GET('/api/audit/summary', { params: { query: { range, ...filters } } })),
    placeholderData: (previous) => previous,
    refetchInterval: 60_000,
  })
  const data = summary.data
  const chart = useMemo(() => (data?.timeline ? { configured: true, ...timelineSeries(data.timeline) } : undefined), [data])

  return (
    <Flex vertical gap={16}>
      <Flex gap={8} wrap align="center">
        <RangeSelect value={range} onChange={setRange} />
        <Select
          allowClear
          placeholder={t('Cluster')}
          style={{ width: 180 }}
          aria-label={t('Cluster')}
          options={fleet.data?.flatMap((env) => env.clusters.map((c) => ({ value: c.id, label: c.name })))}
          onChange={(value?: number) => set({ cluster_id: value })}
        />
        <Select
          allowClear
          placeholder={t('Data of project')}
          style={{ width: 200 }}
          aria-label={t('Data of project')}
          options={projects.data?.map((p) => ({ value: p.id, label: p.slug }))}
          onChange={(value?: number) => set({ project_id: value })}
        />
        <Select
          allowClear
          placeholder={t('Kind of request')}
          style={{ width: 190 }}
          aria-label={t('Kind of request')}
          options={CATEGORY_ORDER.map((c) => ({ value: c, label: t(CATEGORY[c] ?? c) }))}
          onChange={(value?: string) => set({ category: value })}
        />
        <Select
          allowClear
          placeholder={t('Outcome')}
          style={{ width: 170 }}
          aria-label={t('Outcome')}
          options={[
            { value: 'success', label: t('Allowed') },
            { value: 'denied', label: t('Refused') },
            { value: 'failed', label: t('Failed sign-in') },
          ]}
          onChange={(value?: string) => set({ outcome: value })}
        />
      </Flex>
      {summary.isPending && <Skeleton active />}
      {summary.isError && <Alert type="error" showIcon title={summary.error.message} />}
      {data && !data.configured && (
        <Alert type="info" showIcon title={t('Set up the telemetry store (Admin → Telemetry store): who did what is kept there.')} />
      )}
      {data?.error && <Alert type="error" showIcon title={data.error} />}
      {data?.configured && (
        <>
          <Flex gap={12} wrap>
            <Card size="small" style={{ minWidth: 170 }}>
              <Statistic title={t('Requests')} value={count(data.requests ?? 0)} />
            </Card>
            <Card size="small" style={{ minWidth: 170 }}>
              <Statistic title={t('Refused')} value={count(data.denied ?? 0)} />
            </Card>
            <Card size="small" style={{ minWidth: 170 }}>
              <Statistic title={t('Failed sign-ins')} value={count(data.failed ?? 0)} />
            </Card>
            <Card size="small" style={{ minWidth: 170 }}>
              <Statistic
                title={t('Users and API keys')}
                value={(data.principals ?? []).length >= 50 ? '50+' : String((data.principals ?? []).length)}
              />
            </Card>
          </Flex>
          <Flex gap={16} wrap>
            <div style={{ flex: '2 1 520px', minWidth: 0 }}>
              <ChartCard
                title={t('Requests')}
                data={chart}
                fetching={summary.isFetching}
                lines={[{ field: 'requests', name: t('Requests') }]}
                format={count}
                area
              />
            </div>
            <Card size="small" title={t('What kind')} style={{ flex: '1 1 280px' }}>
              {data.categories?.length ? (
                <CategoryBars rows={data.categories} total={data.requests ?? 0} />
              ) : (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('No requests in this time')} />
              )}
            </Card>
          </Flex>
          <ChartCard
            title={t('Refused or failed')}
            data={chart}
            fetching={summary.isFetching}
            lines={[{ field: 'refused', name: t('Refused or failed') }]}
            format={count}
          />
          <Card size="small" title={t('Users and API keys')}>
            <Table<AuditPrincipalRow>
              size="small"
              rowKey="key"
              dataSource={data.principals ?? []}
              pagination={{ pageSize: 15, size: 'small' }}
              scroll={{ x: 1000 }}
              locale={{ emptyText: t('Nobody in this time.') }}
              columns={[
                {
                  title: t('Who'),
                  key: 'who',
                  render: (_, row) => (
                    <PrincipalLabel name={row.name} type={row.type} owner={row.owner} onOpen={() => onPrincipal(row.key)} />
                  ),
                },
                {
                  title: t('Project'),
                  key: 'project',
                  render: (_, row) =>
                    row.project ? (
                      <Tooltip title={row.project.detail}>
                        <Tag color="blue">{row.project.slug}</Tag>
                      </Tooltip>
                    ) : (
                      <Typography.Text type="secondary">–</Typography.Text>
                    ),
                },
                { title: t('Requests'), dataIndex: 'requests', align: 'right', sorter: (a, b) => a.requests - b.requests, render: (v: number) => count(v) },
                { title: t('Reads'), key: 'read', align: 'right', render: (_, row) => count(row.categories.read ?? 0) },
                { title: t('Writes'), key: 'write', align: 'right', render: (_, row) => count(row.categories.write ?? 0) },
                {
                  title: t('Changes'),
                  key: 'changes',
                  align: 'right',
                  render: (_, row) => count((row.categories.admin ?? 0) + (row.categories.security ?? 0)),
                },
                { title: t('Refused'), dataIndex: 'denied', align: 'right', sorter: (a, b) => a.denied - b.denied, render: (v: number) => <RefusedCount value={v} /> },
                { title: t('Failed sign-ins'), dataIndex: 'failed', align: 'right', render: (v: number) => <RefusedCount value={v} failed /> },
                { title: t('Last seen'), dataIndex: 'last_seen', render: (v: string | null) => ago(v) },
                { title: t('Clusters'), dataIndex: 'clusters', render: (v: string[]) => v.join(', ') },
                { title: t('From'), dataIndex: 'ips', render: (v: string[]) => v.join(', ') || '–' },
              ]}
            />
          </Card>
          <Card size="small" title={t('Data used')}>
            <Table<AuditTargetRow>
              size="small"
              rowKey={(row) => `${row.cluster_id}:${row.family_key}`}
              dataSource={data.targets ?? []}
              pagination={{ pageSize: 10, size: 'small' }}
              locale={{ emptyText: t('No index patterns in this time.') }}
              columns={[
                {
                  title: t('Index pattern'),
                  key: 'name',
                  render: (_, row) => (row.family_id ? <Link to={`/catalog/families/${row.family_id}`}>{row.name}</Link> : row.name),
                },
                { title: t('Cluster'), dataIndex: 'cluster' },
                {
                  title: t('Project'),
                  dataIndex: 'project',
                  render: (v: string | null) => (v ? <Tag color="blue">{v}</Tag> : <Typography.Text type="secondary">–</Typography.Text>),
                },
                { title: t('Requests'), dataIndex: 'requests', align: 'right', render: (v: number) => count(v) },
                { title: t('Users and keys'), dataIndex: 'principals', align: 'right' },
                { title: t('Refused'), dataIndex: 'refused', align: 'right', render: (v: number) => <RefusedCount value={v} /> },
              ]}
            />
            {(data.patterns ?? []).length > 0 && (
              <Typography.Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 0, fontSize: 12 }}>{t('Also used, but not one index pattern ES Manager knows (a wildcard, or an index gone before it was collected): {value}', { value: (data.patterns ?? []).map((p) => `${p.name} (${count(p.requests)})`).join(', ') })}
              </Typography.Paragraph>
            )}
          </Card>
        </>
      )}
    </Flex>
  )
}
