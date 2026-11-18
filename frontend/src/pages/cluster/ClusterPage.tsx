import { ExportOutlined, WarningFilled } from '@ant-design/icons'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Alert, Breadcrumb, Card, Col, Descriptions, Flex, Result, Row, Skeleton, Tabs, Tag, Typography } from 'antd'
import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'

import { api, type ClusterDetail, unwrap } from '../../api/client'
import { ActivityTable } from '../../components/ActivityTable'
import { FindingsTable } from '../../components/Findings'
import { DiskMeter, HeapMeter } from '../../components/Meter'
import { CollectionTag, HealthTag } from '../../components/StatusTags'
import { ChartCard, type RangeName, RangeSelect, type SeriesResponse } from '../../components/TimeSeriesChart'
import { STATUS } from '../../theme/viz'
import { ago, bytes, count, dateTime, daysUntil, pct, rate } from '../../utils/format'
import { DataStreamsTab, IndicesTab, NodesTab } from './InventoryTabs'
import { LifecycleTab, SecurityTab, SettingsTab, SnapshotsTab, TemplatesTab } from './ObjectTabs'

function Tile({ label, value, note, alert }: { label: string; value: string; note?: string; alert?: boolean }) {
  return (
    <Card size="small">
      <Typography.Text type="secondary">{label}</Typography.Text>
      <div style={{ fontSize: 22, fontWeight: 600 }}>
        {alert && <WarningFilled style={{ color: STATUS.critical, marginRight: 6, fontSize: 16 }} aria-label="needs attention" />}
        {value}
      </div>
      {note && (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {note}
        </Typography.Text>
      )}
    </Card>
  )
}

function Overview({ cluster }: { cluster: ClusterDetail }) {
  const [range, setRange] = useState<RangeName>('24h')
  const metrics = useQuery({
    queryKey: ['cluster-metrics', cluster.id, range],
    queryFn: async (): Promise<SeriesResponse> =>
      unwrap(await api.GET('/api/clusters/{cluster_id}/metrics', { params: { path: { cluster_id: cluster.id }, query: { range } } })) as unknown as SeriesResponse,
    placeholderData: keepPreviousData,
    refetchInterval: 60_000,
  })
  const health = (cluster.summary.health ?? {}) as Record<string, number | null>
  const shards = (cluster.summary.shards ?? {}) as { unassigned?: Record<string, string>[]; explain?: Record<string, unknown> }
  // Optional extras (disk usage per field) are not part of the read-only setup: no warning for them.
  const missing = Object.entries(cluster.capabilities).filter(([, c]) => {
    const cap = c as { ok: boolean; optional?: boolean }
    return !cap.ok && !cap.optional
  })
  const unassigned = cluster.unassigned_shards ?? 0

  return (
    <Flex vertical gap={16}>
      {missing.length > 0 && (
        <Alert
          type="warning"
          showIcon
          title="Some features are not available with this cluster's account"
          description={missing
            .map(([, c]) => {
              const cap = c as { label: string; needs: string }
              return `${cap.label} (needs ${cap.needs})`
            })
            .join(' · ')}
        />
      )}
      <Row gutter={[12, 12]}>
        <Col xs={12} lg={6}>
          <Tile label="Nodes" value={`${cluster.nodes ?? '–'}`} note={`${cluster.data_nodes ?? '–'} hold data`} />
        </Col>
        <Col xs={12} lg={6}>
          <Tile label="Indices" value={count(cluster.indices)} note={`${count(cluster.docs)} documents`} />
        </Col>
        <Col xs={12} lg={6}>
          <Tile label="Size on disk" value={bytes(cluster.store_bytes)} note="all copies" />
        </Col>
        <Col xs={12} lg={6}>
          <Tile
            label="Shards"
            value={count(cluster.active_shards)}
            note={unassigned ? `${unassigned} unassigned` : 'all assigned'}
            alert={unassigned > 0}
          />
        </Col>
        <Col xs={12} lg={6}>
          <Tile label="Indexing" value={rate(cluster.indexing_rate)} note="documents per second" />
        </Col>
        <Col xs={12} lg={6}>
          <Tile label="Search" value={rate(cluster.search_rate)} note="queries per second" />
        </Col>
        <Col xs={24} lg={12}>
          <Card size="small">
            <Row gutter={16}>
              <Col span={12}>
                <DiskMeter value={cluster.disk_pct_max} />
              </Col>
              <Col span={12}>
                <HeapMeter value={cluster.heap_pct_max} />
              </Col>
            </Row>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              Pending cluster tasks: {health.pending_tasks ?? '–'} · CPU (busiest node): {pct(cluster.cpu_pct_max)}
            </Typography.Text>
          </Card>
        </Col>
      </Row>

      {unassigned > 0 && (
        <Alert
          type="warning"
          showIcon
          title={`${unassigned} shard(s) are not assigned to any node`}
          description={
            <>
              {(shards.unassigned ?? []).slice(0, 5).map((s, i) => (
                <div key={i}>
                  {s.index} shard {s.shard} ({s.prirep === 'p' ? 'primary' : 'replica'}): {s['unassigned.reason'] ?? s.state}
                </div>
              ))}
              {typeof shards.explain?.allocate_explanation === 'string' && (
                <Typography.Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 0 }}>
                  Why: {shards.explain.allocate_explanation}
                </Typography.Paragraph>
              )}
            </>
          }
        />
      )}

      <Flex justify="space-between" align="center" wrap gap={8}>
        <Typography.Title level={4} style={{ margin: 0 }}>
          History
        </Typography.Title>
        <RangeSelect value={range} onChange={setRange} />
      </Flex>
      <Row gutter={[16, 16]}>
        <Col xs={24} xl={12}>
          <ChartCard title="Size on disk" data={metrics.data} fetching={metrics.isFetching} area format={bytes}
            lines={[{ field: 'store.bytes', name: 'Size' }]} />
        </Col>
        <Col xs={24} xl={12}>
          <ChartCard title="Documents" data={metrics.data} fetching={metrics.isFetching} format={count}
            lines={[{ field: 'docs.count', name: 'Documents' }]} />
        </Col>
        <Col xs={24} xl={12}>
          <ChartCard title="Indexing rate (documents/s)" data={metrics.data} fetching={metrics.isFetching} format={rate}
            lines={[{ field: 'indexing.rate', name: 'Indexing' }]} />
        </Col>
        <Col xs={24} xl={12}>
          <ChartCard title="Search rate (queries/s)" data={metrics.data} fetching={metrics.isFetching} format={rate}
            lines={[{ field: 'search.rate', name: 'Search' }]} />
        </Col>
        <Col xs={24}>
          <ChartCard
            title="Resource use of the busiest node (%)"
            data={metrics.data}
            fetching={metrics.isFetching}
            format={pct}
            yMax={100}
            lines={[
              { field: 'disk.used_pct_max', name: 'Disk' },
              { field: 'jvm.heap_pct_max', name: 'Heap' },
              { field: 'cpu.pct_max', name: 'CPU' },
            ]}
          />
        </Col>
      </Row>

      <Card size="small" title="Collection">
        <Descriptions
          size="small"
          column={{ xs: 1, md: 2, xl: 4 }}
          items={Object.entries(cluster.jobs).map(([job, raw]) => {
            const state = raw as { at?: string; ok?: boolean; error?: string; ms?: number }
            return {
              key: job,
              label: job,
              children: state.ok ? (
                <span>
                  {ago(state.at)}
                  {state.ms != null ? ` · ${state.ms} ms` : ''}
                </span>
              ) : (
                <Typography.Text type="danger" title={state.error}>
                  failed {ago(state.at)}
                </Typography.Text>
              ),
            }
          })}
        />
      </Card>
    </Flex>
  )
}

export function ClusterPage() {
  const clusterId = Number(useParams().clusterId)
  const [search, setSearch] = useSearchParams()
  const tab = search.get('tab') ?? 'overview'
  const detail = useQuery({
    queryKey: ['cluster', clusterId],
    queryFn: async (): Promise<ClusterDetail> =>
      unwrap(await api.GET('/api/clusters/{cluster_id}', { params: { path: { cluster_id: clusterId } } })),
    refetchInterval: 30_000,
  })

  if (detail.isError) return <Result status="warning" title="Cluster not found" subTitle={detail.error.message} />
  if (detail.isPending) return <Skeleton active />
  const cluster = detail.data
  const days = daysUntil(cluster.license_expires_at)

  return (
    <>
      <Breadcrumb items={[{ title: <Link to="/">Fleet</Link> }, { title: cluster.name }]} style={{ marginBottom: 8 }} />
      <Flex align="center" gap={10} wrap style={{ marginBottom: 4 }}>
        <Typography.Title level={2} style={{ margin: 0 }}>
          {cluster.name}
        </Typography.Title>
        <HealthTag health={cluster.health} />
        <CollectionTag status={cluster.status} message={cluster.status_message} />
        <Tag>{cluster.environment}</Tag>
      </Flex>
      <Typography.Paragraph type="secondary">
        Elasticsearch {cluster.version ?? '?'} · cluster "{cluster.es_cluster_name ?? '?'}" ·{' '}
        {cluster.license_type ? `${cluster.license_type} license` : 'license unknown'}
        {days != null && cluster.license_type !== 'basic' ? ` (expires ${dateTime(cluster.license_expires_at)})` : ''} ·
        nodes: {cluster.hosts.join(', ')}
        {cluster.kibana_url && (
          <>
            {' · '}
            <a href={cluster.kibana_url} target="_blank" rel="noreferrer">
              Kibana <ExportOutlined />
            </a>
          </>
        )}
      </Typography.Paragraph>
      <Tabs
        activeKey={tab}
        onChange={(key) => setSearch({ tab: key }, { replace: true })}
        destroyOnHidden
        items={[
          { key: 'overview', label: 'Overview', children: <Overview cluster={cluster} /> },
          {
            key: 'findings',
            label: 'Advisor',
            children: <FindingsTable filters={{ status: 'active', cluster_id: clusterId }} showCluster={false} />,
          },
          { key: 'nodes', label: 'Nodes', children: <NodesTab clusterId={clusterId} /> },
          { key: 'indices', label: 'Indices', children: <IndicesTab clusterId={clusterId} /> },
          { key: 'streams', label: 'Data streams', children: <DataStreamsTab clusterId={clusterId} /> },
          { key: 'templates', label: 'Templates', children: <TemplatesTab clusterId={clusterId} /> },
          { key: 'lifecycle', label: 'Lifecycle', children: <LifecycleTab clusterId={clusterId} /> },
          { key: 'snapshots', label: 'Snapshots', children: <SnapshotsTab clusterId={clusterId} /> },
          { key: 'security', label: 'Security', children: <SecurityTab clusterId={clusterId} /> },
          { key: 'settings', label: 'Settings', children: <SettingsTab clusterId={clusterId} /> },
          {
            key: 'activity',
            label: 'Activity',
            children: <ActivityTable filters={{ cluster_id: clusterId }} showCluster={false} />,
          },
        ]}
      />
    </>
  )
}
