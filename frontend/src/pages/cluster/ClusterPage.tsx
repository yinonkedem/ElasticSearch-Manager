import { ExportOutlined, WarningFilled } from '@ant-design/icons'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Alert, Breadcrumb, Card, Col, Descriptions, Flex, Result, Row, Skeleton, Tabs, Tag, Typography } from 'antd'
import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'

import { api, type ClusterDetail, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { ActivityTable } from '../../components/ActivityTable'
import { FindingsTable } from '../../components/Findings'
import { DiskMeter, HeapMeter } from '../../components/Meter'
import { CollectionTag, HealthTag } from '../../components/StatusTags'
import { ChartCard, type RangeName, RangeSelect, type SeriesResponse } from '../../components/TimeSeriesChart'
import { STATUS } from '../../theme/viz'
import { ago, bytes, count, dateTime, daysUntil, ms, pct, rate } from '../../utils/format'
import { DataStreamsTab, IndicesTab, NodesTab } from './InventoryTabs'
import { LifecycleTab, SecurityTab, SettingsTab, SnapshotsTab, TemplatesTab } from './ObjectTabs'
import { ComponentsTab } from './ComponentsTab'
import { ReportTab } from './ReportTab'
import { ScanBar } from './ScanBar'
import { t } from '../../i18n'

/** Fewer nodes answer than the last Nodes scan saw: say so, and where to start (admins). */
function NodesMissing({ missing, known }: { missing: number; known: number }) {
  const { hasRole } = useAuth()
  return (
    <Alert
      type="error"
      showIcon
      title={t('{missing} of {known} nodes are not in the cluster', { missing, known })}
      description={
        <Flex gap={8} wrap>
          <span>{t('Counted by the health check. Scan Nodes to see which ones are missing.')}</span>
          {hasRole('admin') && <Link to="/troubleshooting/node-down">{t("What to do when a node's service stopped")}</Link>}
        </Flex>
      }
    />
  )
}

function Tile({ label, value, note, alert }: { label: string; value: string; note?: string; alert?: boolean }) {
  return (
    <Card size="small">
      <Typography.Text type="secondary">{label}</Typography.Text>
      <div style={{ fontSize: 22, fontWeight: 600 }}>
        {alert && <WarningFilled style={{ color: STATUS.critical, marginInlineEnd: 6, fontSize: 16 }} aria-label={t('needs attention')} />}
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
  // The 5-minute health check counts the nodes; the last Nodes scan says which ones there were.
  const missingNodes = typeof health.nodes === 'number' && typeof health.known_nodes === 'number' ? health.known_nodes - health.nodes : 0

  return (
    <Flex vertical gap={16}>
      {missingNodes > 0 && <NodesMissing missing={missingNodes} known={health.known_nodes ?? 0} />}
      {missing.length > 0 && (
        <Alert
          type="warning"
          showIcon
          title={t("Some features are not available with this cluster's account")}
          description={missing
            .map(([, c]) => {
              const cap = c as { label: string; needs: string }
              return t('{feature} (needs {privilege})', { feature: cap.label, privilege: cap.needs })
            })
            .join(' · ')}
        />
      )}
      <Row gutter={[12, 12]}>
        <Col xs={12} lg={6}>
          <Tile label={t('Nodes')} value={`${cluster.nodes ?? '–'}`} note={t('{value} hold data', { value: cluster.data_nodes ?? '–' })} />
        </Col>
        <Col xs={12} lg={6}>
          <Tile label={t('Indices')} value={count(cluster.indices)} note={t('{docs} documents', { docs: count(cluster.docs) })} />
        </Col>
        <Col xs={12} lg={6}>
          <Tile label={t('Size on disk')} value={bytes(cluster.store_bytes)} note={t('all copies')} />
        </Col>
        <Col xs={12} lg={6}>
          <Tile
            label={t('Shards')}
            value={count(cluster.active_shards)}
            note={unassigned ? t('{count} unassigned', { count: unassigned }) : t('all assigned')}
            alert={unassigned > 0}
          />
        </Col>
        <Col xs={12} lg={6}>
          <Tile label={t('Indexing')} value={rate(cluster.indexing_rate)} note={t('documents per second')} />
        </Col>
        <Col xs={12} lg={6}>
          <Tile label={t('Search')} value={rate(cluster.search_rate)} note={t('queries per second')} />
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
              {t('Pending cluster tasks: {tasks} · CPU (busiest node): {cpu}', { tasks: String(health.pending_tasks ?? '–'), cpu: pct(cluster.cpu_pct_max) })}
            </Typography.Text>
          </Card>
        </Col>
      </Row>

      {unassigned > 0 && (
        <Alert
          type="warning"
          showIcon
          title={t('{unassigned} shard(s) are not assigned to any node', { unassigned })}
          description={
            <>
              {(shards.unassigned ?? []).slice(0, 5).map((s, i) => (
                <div key={i}>
                  {s.prirep === 'p'
                    ? t('{index} shard {shard} (primary): {reason}', { index: s.index, shard: s.shard, reason: s['unassigned.reason'] ?? s.state })
                    : t('{index} shard {shard} (replica): {reason}', { index: s.index, shard: s.shard, reason: s['unassigned.reason'] ?? s.state })}
                </div>
              ))}
              {typeof shards.explain?.allocate_explanation === 'string' && (
                <Typography.Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 0 }}>{t('Why: {allocate_explanation}', { allocate_explanation: shards.explain.allocate_explanation })}
                </Typography.Paragraph>
              )}
            </>
          }
        />
      )}

      <Flex justify="space-between" align="center" wrap gap={8}>
        <Typography.Title level={4} style={{ margin: 0 }}>{t('History')}</Typography.Title>
        <RangeSelect value={range} onChange={setRange} />
      </Flex>
      <Row gutter={[16, 16]}>
        <Col xs={24} xl={12}>
          <ChartCard title={t('Size on disk')} data={metrics.data} fetching={metrics.isFetching} area format={bytes}
            lines={[{ field: 'store.bytes', name: t('Size') }]} />
        </Col>
        <Col xs={24} xl={12}>
          <ChartCard title={t('Documents')} data={metrics.data} fetching={metrics.isFetching} format={count}
            lines={[{ field: 'docs.count', name: t('Documents') }]} />
        </Col>
        <Col xs={24} xl={12}>
          <ChartCard title={t('Indexing rate (documents/s)')} data={metrics.data} fetching={metrics.isFetching} format={rate}
            lines={[{ field: 'indexing.rate', name: t('Indexing') }]} />
        </Col>
        <Col xs={24} xl={12}>
          <ChartCard title={t('Search rate (queries/s)')} data={metrics.data} fetching={metrics.isFetching} format={rate}
            lines={[{ field: 'search.rate', name: t('Search') }]} />
        </Col>
        <Col xs={24}>
          <ChartCard
            title={t('Resource use of the busiest node (%)')}
            data={metrics.data}
            fetching={metrics.isFetching}
            format={pct}
            yMax={100}
            lines={[
              { field: 'disk.used_pct_max', name: t('Disk') },
              { field: 'jvm.heap_pct_max', name: t('Heap') },
              { field: 'cpu.pct_max', name: 'CPU' },
            ]}
          />
        </Col>
      </Row>

      <Card size="small" title={t('Collection')}>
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
                  {state.ms != null ? ` · ${ms(state.ms)}` : ''}
                </span>
              ) : (
                <Typography.Text type="danger" title={state.error}>{t('failed {at}', { at: ago(state.at) })}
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

  if (detail.isError) return <Result status="warning" title={t('Cluster not found')} subTitle={detail.error.message} />
  if (detail.isPending) return <Skeleton active />
  const cluster = detail.data
  const days = daysUntil(cluster.license_expires_at)

  return (
    <>
      <Breadcrumb items={[{ title: <Link to="/">{t('Fleet')}</Link> }, { title: cluster.name }]} style={{ marginBottom: 8 }} />
      <Flex align="center" gap={10} wrap style={{ marginBottom: 4 }}>
        <Typography.Title level={2} style={{ margin: 0 }}>
          {cluster.name}
        </Typography.Title>
        <HealthTag health={cluster.health} />
        <CollectionTag status={cluster.status} message={cluster.status_message} />
        <Tag>{cluster.environment}</Tag>
      </Flex>
      <Typography.Paragraph type="secondary">
        {[
          t('Elasticsearch {version}', { version: cluster.version ?? '?' }),
          t('cluster "{name}"', { name: cluster.es_cluster_name ?? '?' }),
          cluster.license_type
            ? days != null && cluster.license_type !== 'basic'
              ? t('{license} license (expires {date})', { license: cluster.license_type, date: dateTime(cluster.license_expires_at) })
              : t('{license} license', { license: cluster.license_type })
            : t('license unknown'),
          t('nodes: {hosts}', { hosts: cluster.hosts.join(', ') }),
        ].join(' · ')}
        {cluster.kibana_url && (
          <>
            {' · '}
            <a href={cluster.kibana_url} target="_blank" rel="noreferrer">
              Kibana <ExportOutlined />
            </a>
          </>
        )}
      </Typography.Paragraph>
      <ScanBar clusterId={clusterId} collection={cluster.collection} version={cluster.version} />
      <Tabs
        activeKey={tab}
        onChange={(key) => setSearch({ tab: key }, { replace: true })}
        destroyOnHidden
        items={[
          { key: 'overview', label: t('Overview'), children: <Overview cluster={cluster} /> },
          { key: 'report', label: t('Report'), children: <ReportTab clusterId={clusterId} /> },
          {
            key: 'findings',
            label: t('Advisor'),
            children: <FindingsTable filters={{ status: 'active', cluster_id: clusterId }} showCluster={false} />,
          },
          { key: 'nodes', label: t('Nodes'), children: <NodesTab clusterId={clusterId} /> },
          { key: 'components', label: t('Servers and components'), children: <ComponentsTab clusterId={clusterId} /> },
          { key: 'indices', label: t('Indices'), children: <IndicesTab clusterId={clusterId} /> },
          { key: 'streams', label: t('Data streams'), children: <DataStreamsTab clusterId={clusterId} /> },
          { key: 'templates', label: t('Templates'), children: <TemplatesTab clusterId={clusterId} /> },
          { key: 'lifecycle', label: t('Lifecycle'), children: <LifecycleTab clusterId={clusterId} /> },
          { key: 'snapshots', label: t('Snapshots'), children: <SnapshotsTab clusterId={clusterId} /> },
          { key: 'security', label: t('Security'), children: <SecurityTab clusterId={clusterId} /> },
          { key: 'settings', label: t('Settings'), children: <SettingsTab clusterId={clusterId} /> },
          {
            key: 'activity',
            label: t('Activity'),
            children: <ActivityTable filters={{ cluster_id: clusterId }} showCluster={false} />,
          },
        ]}
      />
    </>
  )
}
