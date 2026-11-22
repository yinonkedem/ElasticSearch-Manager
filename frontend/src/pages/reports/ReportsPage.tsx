import { DownloadOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Card, Empty, Flex, Segmented, Statistic, Table, Tabs, Tag, Tooltip, Typography } from 'antd'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { api, type ReportWatermark, unwrap } from '../../api/client'
import { TimeSeriesChart } from '../../components/TimeSeriesChart'
import { INK, SERIES } from '../../theme/viz'
import { bytes, count, date as formatDate, dateTime, rate } from '../../utils/format'
import { language, t } from '../../i18n'
import { watermarkText } from '../cluster/watermark'

type Row = Record<string, unknown>

function hours(value: unknown): string {
  if (typeof value !== 'number') return '–'
  return value < 48 ? t('{count} h', { count: value.toFixed(value < 10 ? 1 : 0) }) : t('{count} days', { count: (value / 24).toFixed(1) })
}

function Csv({ path }: { path: string }) {
  return (
    // A link, not a fetch: the language goes in the address, so the file comes in the page's language.
    <Button icon={<DownloadOutlined />} href={`${path}?lang=${language()}`}>
      CSV
    </Button>
  )
}

function Bar({ share }: { share: number }) {
  return (
    <div aria-hidden style={{ height: 6, minWidth: 80, background: INK.grid, borderRadius: 3 }}>
      <div style={{ width: `${Math.max(1, Math.min(100, share * 100))}%`, height: 6, background: SERIES[0], borderRadius: 3 }} />
    </div>
  )
}

function Forecast({ row }: { row: Row }) {
  const days = row.days_to_watermark as number | null
  const history = row.history_days as number
  if (days != null) {
    const date = new Date(Date.now() + days * 86_400_000)
    return days > 3650 ? (
      <Typography.Text>{t('more than 10 years')}</Typography.Text>
    ) : (
      <Tooltip title={t('At {size} a day; low watermark {watermark}', { size: bytes(row.growth_per_day as number), watermark: watermarkText(row.watermark as ReportWatermark | null) })}>
        <Typography.Text strong={days < 90} type={days < 30 ? 'danger' : undefined}>{t('in {days} days ({date})', { days: Math.round(days), date: formatDate(date.toISOString()) })}</Typography.Text>
      </Tooltip>
    )
  }
  if (history < 2) return <Typography.Text type="secondary">{t('not enough history yet ({history} days)', { history })}</Typography.Text>
  return <Typography.Text type="secondary">{t('not filling up')}</Typography.Text>
}

function CapacityTab() {
  const capacity = useQuery({ queryKey: ['report-capacity'], queryFn: async () => unwrap(await api.GET('/api/reports/capacity')) })
  const data = capacity.data
  return (
    <Flex vertical gap={12}>
      <Flex justify="space-between" align="center" wrap gap={8}>
        <Typography.Text type="secondary">
          {t("When each cluster's data nodes reach their low watermark (from the cluster's settings: no new shards go there), at the pace the stored data grew in the last 30 days.")}
        </Typography.Text>
        <Csv path="/api/reports/capacity.csv" />
      </Flex>
      {data && !data.configured && (
        <Alert type="info" showIcon title={t('Set up the telemetry store (Admin) to see how fast the clusters grow.')} />
      )}
      <Table<Row>
        rowKey={(row) => String(row.cluster_id)}
        size="middle"
        loading={capacity.isPending}
        dataSource={(data?.clusters ?? []) as Row[]}
        pagination={false}
        expandable={{
          rowExpandable: (row) => ((row.points as unknown[]) ?? []).length > 1,
          expandedRowRender: (row) => {
            const points = row.points as [number, number][]
            return (
              <TimeSeriesChart
                timestamps={points.map((p) => p[0])}
                series={[{ name: t('Stored (all copies)'), values: points.map((p) => p[1]) }]}
                format={bytes}
                area
              />
            )
          },
        }}
        columns={[
          {
            title: t('Cluster'),
            key: 'cluster',
            render: (_, row) => (
              <Flex gap={6} align="center">
                <Tag>{String(row.environment)}</Tag>
                <Link to={`/clusters/${row.cluster_id}`}>{String(row.cluster)}</Link>
              </Flex>
            ),
          },
          { title: t('Data nodes'), dataIndex: 'data_nodes', align: 'right' },
          {
            title: t('Disk used'),
            key: 'disk',
            render: (_, row) => {
              const total = row.disk_total as number
              const used = row.disk_used as number
              return (
                <Flex vertical gap={2} style={{ minWidth: 160 }}>
                  <span>
                    {t('{used} of {total}', { used: bytes(used), total: bytes(total) })}
                  </span>
                  <Bar share={total ? used / total : 0} />
                </Flex>
              )
            },
          },
          {
            title: t('Fullest node'),
            dataIndex: 'fullest_node_pct',
            align: 'right',
            render: (v: number | null) => (v == null ? '–' : `${Math.round(v)}%`),
          },
          { title: t('Stored'), dataIndex: 'store_bytes', align: 'right', render: (v: number | null) => bytes(v) },
          {
            title: t('Growth a day'),
            dataIndex: 'growth_per_day',
            align: 'right',
            render: (v: number | null) => (v == null ? '–' : `${v < 0 ? '−' : ''}${bytes(Math.abs(v))}`),
          },
          { title: t('Reaches the watermark'), key: 'forecast', render: (_, row) => <Forecast row={row} /> },
        ]}
      />
    </Flex>
  )
}

function GrowthTab() {
  const [range, setRange] = useState<'7d' | '30d'>('7d')
  const growth = useQuery({
    queryKey: ['report-growth', range],
    queryFn: async () => unwrap(await api.GET('/api/reports/growth', { params: { query: { range } } })),
  })
  return (
    <Flex vertical gap={12}>
      <Flex justify="space-between" align="center" wrap gap={8}>
        <Segmented
          value={range}
          onChange={(v) => setRange(v as '7d' | '30d')}
          options={[
            { label: t('Last 7 days'), value: '7d' },
            { label: t('Last 30 days'), value: '30d' },
          ]}
        />
        <Csv path={`/api/reports/growth.csv?range=${range}`} />
      </Flex>
      {growth.data && !growth.data.configured && (
        <Alert type="info" showIcon title={t('Set up the telemetry store (Admin) to see growth.')} />
      )}
      <Table<Row>
        rowKey={(row) => `${row.cluster_id}:${row.family_key}`}
        size="middle"
        loading={growth.isPending}
        dataSource={(growth.data?.rows ?? []) as Row[]}
        pagination={{ pageSize: 20, size: 'small', hideOnSinglePage: true }}
        locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('No history in this time yet')} /> }}
        columns={[
          {
            title: t('Index pattern'),
            key: 'name',
            render: (_, row) =>
              row.family_id ? <Link to={`/catalog/families/${row.family_id}`}>{String(row.name)}</Link> : String(row.name),
          },
          { title: t('Cluster'), dataIndex: 'cluster' },
          { title: t('Project'), dataIndex: 'project', render: (v: string | null) => (v ? <Tag color="blue">{v}</Tag> : '–') },
          { title: t('Then'), dataIndex: 'first_bytes', align: 'right', render: (v: number) => bytes(v) },
          { title: t('Now'), dataIndex: 'last_bytes', align: 'right', render: (v: number) => bytes(v) },
          {
            title: t('Grew'),
            dataIndex: 'growth_bytes',
            align: 'right',
            render: (v: number) => `${v < 0 ? '−' : '+'}${bytes(Math.abs(v))}`,
          },
          { title: t('A day'), dataIndex: 'per_day', align: 'right', render: (v: number | null) => (v == null ? '–' : bytes(v)) },
        ]}
      />
    </Flex>
  )
}

function ShowbackTab() {
  const [range, setRange] = useState<'7d' | '30d'>('30d')
  const showback = useQuery({
    queryKey: ['report-showback', range],
    queryFn: async () => unwrap(await api.GET('/api/reports/showback', { params: { query: { range } } })),
  })
  return (
    <Flex vertical gap={12}>
      <Flex justify="space-between" align="center" wrap gap={8}>
        <Flex gap={12} align="center" wrap>
          <Segmented
            value={range}
            onChange={(v) => setRange(v as '7d' | '30d')}
            options={[
              { label: t('Requests in 7 days'), value: '7d' },
              { label: t('Requests in 30 days'), value: '30d' },
            ]}
          />
          <Typography.Text type="secondary">{t('Storage is now; requests come from the audit logs.')}</Typography.Text>
        </Flex>
        <Csv path={`/api/reports/showback.csv?range=${range}`} />
      </Flex>
      <Table<Row>
        rowKey={(row) => String(row.project)}
        size="middle"
        loading={showback.isPending}
        dataSource={(showback.data?.projects ?? []) as Row[]}
        pagination={false}
        scroll={{ x: 1000 }}
        columns={[
          {
            title: t('Project'),
            key: 'project',
            render: (_, row) =>
              row.project_id ? (
                <Link to={`/projects/${row.project_id}`}>{String(row.project)}</Link>
              ) : (
                <Typography.Text type="secondary">{String(row.name)}</Typography.Text>
              ),
          },
          { title: t('Index patterns'), dataIndex: 'patterns', align: 'right' },
          { title: t('Indices'), dataIndex: 'indices', align: 'right', render: (v: number) => count(v) },
          { title: t('Shards'), dataIndex: 'shards', align: 'right', render: (v: number) => count(v) },
          { title: t('Documents'), dataIndex: 'docs', align: 'right', render: (v: number) => count(v) },
          { title: t('Stored'), dataIndex: 'store_bytes', align: 'right', render: (v: number) => bytes(v) },
          {
            title: t('Share'),
            dataIndex: 'share',
            render: (v: number) => (
              <Flex gap={8} align="center">
                <Bar share={v} />
                <span style={{ minWidth: 40, textAlign: 'end' }}>{(v * 100).toFixed(v < 0.01 ? 1 : 0)}%</span>
              </Flex>
            ),
          },
          { title: t('Indexing'), dataIndex: 'indexing_rate', align: 'right', render: (v: number) => rate(v) },
          { title: t('Search'), dataIndex: 'search_rate', align: 'right', render: (v: number) => rate(v) },
          {
            title: t('Requests'),
            dataIndex: 'requests',
            align: 'right',
            render: (v: number | null) => (v == null ? '–' : count(v)),
          },
        ]}
      />
    </Flex>
  )
}

function RequestsTab() {
  const times = useQuery({ queryKey: ['report-requests'], queryFn: async () => unwrap(await api.GET('/api/reports/requests')) })
  const stages = times.data?.stages ?? {}
  const stage = (key: string, title: string) => {
    const s = (stages[key] ?? {}) as { count?: number; median_hours?: number | null; p90_hours?: number | null }
    return (
      <Card size="small" style={{ minWidth: 220 }}>
        <Statistic title={title} value={hours(s.median_hours)} suffix={<span style={{ fontSize: 13 }}>{' '}{t('median')}</span>} />
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {t('9 in 10 within {time} · {count} request(s)', { time: hours(s.p90_hours), count: s.count ?? 0 })}
        </Typography.Text>
      </Card>
    )
  }
  return (
    <Flex vertical gap={12}>
      <Flex justify="space-between" align="center" wrap gap={8}>
        <Flex gap={12} wrap>
          {stage('to_review', t('Sent → first review'))}
          {stage('to_decision', t('Sent → decision'))}
          {stage('to_setup', t('Approved → set up'))}
        </Flex>
        <Csv path="/api/reports/requests.csv" />
      </Flex>
      {(times.data?.waiting ?? []).length > 0 && (
        <Alert
          type="warning"
          showIcon
          title={t('{length} request(s) waiting', { length: times.data?.waiting.length })}
          description={(times.data?.waiting as Row[]).map((r) => `${r.number} (${hours(r.waiting_hours)})`).join(', ')}
        />
      )}
      <Table<Row>
        rowKey={(row) => String(row.number)}
        size="middle"
        loading={times.isPending}
        dataSource={(times.data?.requests ?? []) as Row[]}
        pagination={{ pageSize: 20, size: 'small', hideOnSinglePage: true }}
        columns={[
          { title: t('Request'), dataIndex: 'number' },
          { title: t('Title'), dataIndex: 'title' },
          { title: t('Status'), dataIndex: 'status', render: (v: string) => <Tag>{v.replace('_', ' ')}</Tag> },
          { title: t('Sent'), dataIndex: 'submitted_at', render: (v: string) => dateTime(v) },
          { title: t('To first review'), dataIndex: 'to_review_hours', align: 'right', render: hours },
          { title: t('To decision'), dataIndex: 'to_decision_hours', align: 'right', render: hours },
          { title: t('To set up'), dataIndex: 'to_setup_hours', align: 'right', render: hours },
          { title: t('Decided by'), dataIndex: 'decided_by', render: (v: string | null) => v ?? '–' },
        ]}
      />
    </Flex>
  )
}

export function ReportsPage() {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') ?? 'capacity'
  return (
    <>
      <Typography.Title level={2}>{t('Reports')}</Typography.Title>
      <Tabs
        activeKey={tab}
        onChange={(key) => setParams({ tab: key }, { replace: true })}
        destroyOnHidden
        items={[
          { key: 'capacity', label: t('Capacity'), children: <CapacityTab /> },
          { key: 'growth', label: t('Growth'), children: <GrowthTab /> },
          { key: 'showback', label: t('Usage by project'), children: <ShowbackTab /> },
          { key: 'requests', label: t('Request turnaround'), children: <RequestsTab /> },
        ]}
      />
    </>
  )
}
