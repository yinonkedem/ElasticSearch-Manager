import { WarningFilled } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Flex, Input, Switch, Table, Tag, Tooltip, Typography } from 'antd'
import { useState } from 'react'

import { api, type DataStreamInfo, type IndexInfo, type NodeInfo, unwrap } from '../../api/client'
import { ContentTag, ModeTag } from '../../components/CatalogTags'
import { Meter } from '../../components/Meter'
import { HealthTag } from '../../components/StatusTags'
import { STATUS } from '../../theme/viz'
import { ago, bytes, count, dateTime, pct, rate } from '../../utils/format'
import { t } from '../../i18n'

function uptime(ms: unknown): string {
  const value = typeof ms === 'number' ? ms : null
  if (value == null) return '–'
  const days = Math.floor(value / 86_400_000)
  return days >= 1 ? `${days} d` : `${Math.round(value / 3_600_000)} h`
}

export function NodesTab({ clusterId }: { clusterId: number }) {
  const nodes = useQuery({
    queryKey: ['nodes', clusterId],
    queryFn: async (): Promise<NodeInfo[]> =>
      unwrap(await api.GET('/api/clusters/{cluster_id}/nodes', { params: { path: { cluster_id: clusterId } } })),
    refetchInterval: 60_000,
  })
  return (
    <Table<NodeInfo>
      rowKey="node_id"
      size="middle"
      loading={nodes.isPending}
      dataSource={nodes.data}
      pagination={false}
      scroll={{ x: 1300 }}
      columns={[
        {
          title: t('Node'),
          key: 'name',
          render: (_, n) => (
            <Flex vertical>
              <Typography.Text strong>
                {n.name} {n.left_at && <Tag color="error">{t('left {left_at}', { left_at: ago(n.left_at) })}</Tag>}
              </Typography.Text>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {n.host} · {n.ip}
              </Typography.Text>
            </Flex>
          ),
        },
        { title: t('Tier'), dataIndex: 'tier', render: (tier: string) => <Tag>{tier}</Tag> },
        {
          title: t('Roles'),
          dataIndex: 'roles',
          render: (roles: string[]) => (
            <Tooltip title={roles.join(', ')}>
              <Typography.Text type="secondary">{t('{count} roles', { count: roles.length })}</Typography.Text>
            </Tooltip>
          ),
        },
        { title: t('Version'), dataIndex: 'version' },
        {
          title: t('Operating system'),
          key: 'os',
          render: (_, n) => (
            <Flex vertical>
              <span>{n.os ?? '–'}</span>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {[n.cpu_count != null ? t('{count} CPUs', { count: n.cpu_count }) : null, n.jvm_version ? `Java ${n.jvm_version}` : null].filter(Boolean).join(' · ')}
              </Typography.Text>
            </Flex>
          ),
        },
        {
          title: t('Disk'),
          key: 'disk',
          width: 150,
          render: (_, n) => (
            <Meter label={t('{size} free', { size: bytes(n.stats.disk_available as number) })} value={n.stats.disk_pct as number} warn={85} critical={90} />
          ),
        },
        {
          title: t('Heap'),
          key: 'heap',
          width: 150,
          render: (_, n) => (
            <Meter label={t('of {heap_max_bytes}', { heap_max_bytes: bytes(n.heap_max_bytes) })} value={n.stats.heap_pct as number} warn={75} critical={85} />
          ),
        },
        { title: 'CPU', key: 'cpu', render: (_, n) => pct(n.stats.cpu_pct as number) },
        { title: t('Load 1m'), key: 'load', render: (_, n) => (n.stats.load_1m as number | undefined)?.toFixed(2) ?? '–' },
        { title: t('Shards'), key: 'shards', align: 'right', render: (_, n) => count(n.stats.shards as number) },
        {
          title: t('Rejections'),
          key: 'rejections',
          align: 'right',
          render: (_, n) => {
            const total = ((n.stats.write_rejected as number) ?? 0) + ((n.stats.search_rejected as number) ?? 0)
            return total > 0 ? (
              <Tooltip title={t("Requests rejected because the node's queues were full (since the node started)")}>
                <span>
                  <WarningFilled style={{ color: STATUS.warning, marginInlineEnd: 4 }} />
                  {count(total)}
                </span>
              </Tooltip>
            ) : (
              '0'
            )
          },
        },
        { title: t('Uptime'), key: 'uptime', render: (_, n) => uptime(n.stats.uptime_ms) },
      ]}
    />
  )
}

function fieldsUsage(index: IndexInfo) {
  if (index.field_count == null) return '–'
  const limit = index.fields_limit ?? 1000
  const near = index.field_count >= 0.8 * limit
  return (
    <Tooltip title={t('{field_count} of {limit} fields allowed (index.mapping.total_fields.limit)', { field_count: index.field_count, limit })}>
      <span>
        {near && <WarningFilled style={{ color: STATUS.warning, marginInlineEnd: 4 }} aria-label={t('close to the limit')} />}
        {index.field_count}
      </span>
    </Tooltip>
  )
}

const DAY = 86_400_000

/** Days with neither a search nor a write, up to its last scan; null: not known yet (two scans compare). */
export function unusedDays(index: IndexInfo): number | null {
  if (!index.no_search_since || !index.no_write_since || !index.last_seen_at) return null
  const since = Math.max(Date.parse(index.no_search_since), Date.parse(index.no_write_since))
  return Math.max(Date.parse(index.last_seen_at) - since, 0) / DAY
}

function LastUsed({ index }: { index: IndexInfo }) {
  const days = unusedDays(index)
  if (days == null) {
    return (
      <Tooltip title={t('Not known yet: the Indices scan compares two scans.')}>
        <Typography.Text type="secondary">–</Typography.Text>
      </Tooltip>
    )
  }
  const detail = [
    t('No search seen since {when}', { when: dateTime(index.no_search_since) }),
    t('No write seen since {when}', { when: dateTime(index.no_write_since) }),
  ].join(' · ')
  return (
    <Tooltip title={detail}>
      {days < 1 ? (
        <Typography.Text>{t('in use')}</Typography.Text>
      ) : (
        <Typography.Text type={days >= 30 ? 'warning' : 'secondary'}>{t('not used for {days} d', { days: Math.floor(days) })}</Typography.Text>
      )}
    </Tooltip>
  )
}

export function IndicesTab({ clusterId }: { clusterId: number }) {
  const [q, setQ] = useState('')
  const [hidden, setHidden] = useState(false)
  const indices = useQuery({
    queryKey: ['indices', clusterId, q, hidden],
    queryFn: async (): Promise<IndexInfo[]> =>
      unwrap(
        await api.GET('/api/clusters/{cluster_id}/indices', {
          params: { path: { cluster_id: clusterId }, query: { q: q || undefined, include_hidden: hidden } },
        }),
      ),
  })
  return (
    <Flex vertical gap={12}>
      <Flex gap={12} align="center" wrap>
        <Input.Search allowClear placeholder={t('Index name contains…')} style={{ width: 280 }} onSearch={setQ} />
        <Flex gap={6} align="center">
          <Switch size="small" checked={hidden} onChange={setHidden} />{' '}{t('Show hidden and system indices')}</Flex>
        <Typography.Text type="secondary">{indices.data ? t('{count} indices', { count: indices.data.length }) : ''}</Typography.Text>
      </Flex>
      <Table<IndexInfo>
        rowKey="uuid"
        size="small"
        loading={indices.isPending}
        dataSource={indices.data}
        pagination={{ pageSize: 50, showSizeChanger: false }}
        scroll={{ x: 1200 }}
        columns={[
          {
            title: t('Index'),
            dataIndex: 'name',
            render: (name: string, index) => (
              <Flex vertical>
                <Typography.Text>{name}</Typography.Text>
                {index.data_stream && (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>{t('data stream {data_stream}', { data_stream: index.data_stream })}
                  </Typography.Text>
                )}
              </Flex>
            ),
          },
          {
            title: t('Type'),
            key: 'type',
            render: (_, index) => (
              <Flex gap={2} wrap>
                <ModeTag mode={index.index_mode} />
                <ContentTag content={index.content} />
              </Flex>
            ),
          },
          { title: t('Health'), dataIndex: 'health', render: (h: string, index) => (index.status === 'close' ? <Tag>{t('closed')}</Tag> : <HealthTag health={h} />) },
          {
            title: t('Shards'),
            key: 'shards',
            render: (_, i) => (
              <Tooltip title={i.pri_segments != null ? t('{count} segments in its primary shards', { count: i.pri_segments }) : undefined}>
                {`${i.primaries ?? '–'} × ${1 + (i.replicas ?? 0)}`}
              </Tooltip>
            ),
          },
          {
            title: t('Documents'),
            key: 'docs',
            align: 'right',
            sorter: (a, b) => (a.top_level_docs ?? a.docs_count ?? 0) - (b.top_level_docs ?? b.docs_count ?? 0),
            render: (_, i) => count(i.top_level_docs ?? i.docs_count),
          },
          {
            title: t('Size'),
            dataIndex: 'store_bytes',
            align: 'right',
            sorter: (a, b) => (a.store_bytes ?? 0) - (b.store_bytes ?? 0),
            render: (v: number) => bytes(v),
          },
          { title: t('Fields'), key: 'fields', align: 'right', render: (_, i) => fieldsUsage(i) },
          {
            title: t('Lifecycle'),
            key: 'lifecycle',
            render: (_, i) =>
              i.lifecycle_error ? (
                <Tooltip title={i.lifecycle_error}>
                  <Tag color="error" icon={<WarningFilled />}>{t('error')}</Tag>
                </Tooltip>
              ) : i.lifecycle ? (
                <Typography.Text type="secondary">
                  {String(i.lifecycle.policy ?? t('data stream lifecycle'))}
                  {i.lifecycle.phase ? ` · ${String(i.lifecycle.phase)}` : ''}
                </Typography.Text>
              ) : (
                <Typography.Text type="secondary">{t('none')}</Typography.Text>
              ),
          },
          { title: t('Indexing'), dataIndex: 'indexing_rate', align: 'right', render: (v: number) => rate(v) },
          { title: t('Search'), dataIndex: 'search_rate', align: 'right', render: (v: number) => rate(v) },
          {
            title: t('Last used'),
            key: 'used',
            sorter: (a, b) => (unusedDays(a) ?? -1) - (unusedDays(b) ?? -1),
            render: (_, i) => <LastUsed index={i} />,
          },
          { title: t('Created'), dataIndex: 'created_at_es', render: (v: string) => <Tooltip title={dateTime(v)}>{ago(v)}</Tooltip> },
        ]}
      />
    </Flex>
  )
}

export function DataStreamsTab({ clusterId }: { clusterId: number }) {
  const streams = useQuery({
    queryKey: ['streams', clusterId],
    queryFn: async (): Promise<DataStreamInfo[]> =>
      unwrap(await api.GET('/api/clusters/{cluster_id}/data-streams', { params: { path: { cluster_id: clusterId } } })),
  })
  return (
    <Table<DataStreamInfo>
      rowKey="name"
      size="middle"
      loading={streams.isPending}
      dataSource={streams.data}
      pagination={false}
      locale={{ emptyText: t('No data streams on this cluster') }}
      columns={[
        {
          title: t('Data stream'),
          dataIndex: 'name',
          render: (name: string, ds) => (
            <Flex vertical>
              <Typography.Text>{name}</Typography.Text>
              {ds.ds_type && (
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {t('{ds_type} · dataset {dataset} · namespace {namespace}', { ds_type: ds.ds_type, dataset: ds.dataset, namespace: ds.namespace })}
                </Typography.Text>
              )}
            </Flex>
          ),
        },
        { title: t('Mode'), dataIndex: 'index_mode', render: (m: string) => <ModeTag mode={m ?? 'standard'} /> },
        { title: t('Template'), dataIndex: 'template' },
        {
          title: t('Lifecycle'),
          key: 'lifecycle',
          render: (_, ds) =>
            ds.ilm_policy
              ? `ILM: ${ds.ilm_policy}`
              : ds.lifecycle
                ? t('keeps {retention}', { retention: String((ds.lifecycle as Record<string, unknown>).data_retention ?? t('forever')) })
                : t('none'),
        },
        { title: t('Backing indices'), dataIndex: 'backing_count', align: 'right' },
        { title: t('Size'), dataIndex: 'store_bytes', align: 'right', render: (v: number) => bytes(v) },
        { title: t('Newest document'), dataIndex: 'max_timestamp', render: (v: string) => <Tooltip title={dateTime(v)}>{ago(v)}</Tooltip> },
        { title: t('Health'), dataIndex: 'health', render: (h: string) => <HealthTag health={h} /> },
      ]}
    />
  )
}
