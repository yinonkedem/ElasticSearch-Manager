import { WarningFilled } from '@ant-design/icons'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Alert, Descriptions, Drawer, Flex, Skeleton, Table, Tabs, Tag, Tooltip, Typography } from 'antd'
import { useState } from 'react'
import { Link } from 'react-router'

import { api, type FamilyDetail, type IndexInfo, unwrap } from '../../api/client'
import { ContentTag, KindTag, ModeTag } from '../../components/CatalogTags'
import { HealthTag } from '../../components/StatusTags'
import { ChartCard, type RangeName, RangeSelect, type SeriesResponse } from '../../components/TimeSeriesChart'
import { ago, bytes, count, dateTime, rate } from '../../utils/format'

function Growth({ familyId }: { familyId: number }) {
  const [range, setRange] = useState<RangeName>('7d')
  const metrics = useQuery({
    queryKey: ['family-metrics', familyId, range],
    queryFn: async (): Promise<SeriesResponse> =>
      unwrap(
        await api.GET('/api/catalog/families/{family_id}/metrics', {
          params: { path: { family_id: familyId }, query: { range } },
        }),
      ) as unknown as SeriesResponse,
    placeholderData: keepPreviousData,
  })
  return (
    <Flex vertical gap={12}>
      <RangeSelect value={range} onChange={setRange} />
      <ChartCard title="Size on disk" area data={metrics.data} fetching={metrics.isFetching} format={bytes}
        lines={[{ field: 'store.bytes', name: 'Size' }]} />
      <ChartCard title="Documents" data={metrics.data} fetching={metrics.isFetching} format={count}
        lines={[{ field: 'docs.count', name: 'Documents' }]} />
      <ChartCard title="Indexing rate (documents/s)" data={metrics.data} fetching={metrics.isFetching} format={rate}
        lines={[{ field: 'indexing.rate', name: 'Indexing' }]} />
    </Flex>
  )
}

export function FamilyDrawer({ familyId, onClose }: { familyId: number | null; onClose: () => void }) {
  const detail = useQuery({
    queryKey: ['family', familyId],
    enabled: familyId !== null,
    queryFn: async (): Promise<FamilyDetail> =>
      unwrap(await api.GET('/api/catalog/families/{family_id}', { params: { path: { family_id: familyId ?? 0 } } })),
  })
  const fam = detail.data
  const conflicts = Object.entries(fam?.type_conflicts ?? {}) as [string, Record<string, string[]>][]

  return (
    <Drawer open={familyId !== null} onClose={onClose} size="large" title={fam?.name ?? 'Index pattern'}>
      {!fam ? (
        <Skeleton active />
      ) : (
        <Flex vertical gap={16}>
          <Flex gap={4} wrap>
            <KindTag kind={fam.kind} />
            <ModeTag mode={fam.index_mode} />
            <ContentTag content={fam.content} />
            {fam.ds_type && <Tag>{fam.ds_type}</Tag>}
          </Flex>
          {conflicts.length > 0 && (
            <Alert
              type="warning"
              showIcon
              title={`${conflicts.length} field(s) have different types in different indices`}
              description={
                <>
                  {conflicts.map(([path, types]) => (
                    <div key={path}>
                      <Typography.Text code>{path}</Typography.Text>{' '}
                      {Object.entries(types)
                        .map(([type, indices]) => `${type} in ${indices.length} index(es)`)
                        .join(', ')}
                    </div>
                  ))}
                  <Typography.Text type="secondary">
                    Searches and Kibana data views across this pattern cannot treat these fields as one type.
                  </Typography.Text>
                </>
              }
            />
          )}
          <Descriptions
            size="small"
            column={2}
            bordered
            items={[
              { key: 'cluster', label: 'Cluster', children: <Link to={`/clusters/${fam.cluster_id}`}>{fam.cluster}</Link> },
              { key: 'env', label: 'Environment', children: fam.environment },
              { key: 'pattern', label: 'Pattern', children: <Typography.Text code>{fam.pattern}</Typography.Text> },
              {
                key: 'template',
                label: 'Template',
                children: fam.template_summary
                  ? `${String(fam.template_summary.name)} (priority ${String(fam.template_summary.priority ?? fam.template_summary.order ?? '–')})`
                  : fam.template ?? 'none',
              },
              { key: 'indices', label: 'Indices', children: fam.index_count },
              { key: 'shards', label: 'Shards', children: fam.shards },
              { key: 'docs', label: 'Documents', children: count(fam.docs_count) },
              { key: 'size', label: 'Size', children: `${bytes(fam.store_bytes)} (${bytes(fam.pri_store_bytes)} primary)` },
              {
                key: 'lifecycle',
                label: 'Lifecycle',
                children: fam.lifecycle_errors ? (
                  <span>
                    <WarningFilled style={{ color: '#d03b3b', marginRight: 4 }} />
                    {fam.lifecycle_errors} index(es) in error
                  </span>
                ) : (
                  fam.lifecycle_policy ?? 'none'
                ),
              },
              { key: 'fields', label: 'Fields (largest mapping)', children: fam.max_field_count ?? '–' },
              { key: 'oldest', label: 'Oldest index', children: dateTime(fam.oldest_created_at) },
              { key: 'newest', label: 'Newest index', children: fam.newest_index },
              { key: 'indexing', label: 'Indexing', children: rate(fam.indexing_rate) },
              { key: 'search', label: 'Search', children: rate(fam.search_rate) },
            ]}
          />
          <Tabs
            items={[
              {
                key: 'fields',
                label: `Fields (${fam.fields.length})`,
                children: (
                  <Table
                    rowKey="path"
                    size="small"
                    dataSource={fam.fields}
                    pagination={{ pageSize: 25, hideOnSinglePage: true }}
                    columns={[
                      { title: 'Field', dataIndex: 'path', render: (p: string) => <Typography.Text code>{p}</Typography.Text> },
                      {
                        title: 'Type',
                        dataIndex: 'type',
                        render: (t: string, f) =>
                          conflicts.some(([path]) => path === (f as { path: string }).path) ? (
                            <Tooltip title="Typed differently in other indices of this pattern">
                              <Tag color="warning" icon={<WarningFilled />}>
                                {t}
                              </Tag>
                            </Tooltip>
                          ) : (
                            <Tag>{t}</Tag>
                          ),
                      },
                      {
                        title: 'Settings',
                        dataIndex: 'params',
                        render: (params: Record<string, unknown>) =>
                          Object.entries(params ?? {})
                            .map(([k, v]) => `${k}: ${JSON.stringify(v)}`)
                            .join(', '),
                      },
                    ]}
                  />
                ),
              },
              {
                key: 'indices',
                label: `Indices (${fam.indices.length})`,
                children: (
                  <Table<IndexInfo>
                    rowKey="uuid"
                    size="small"
                    dataSource={fam.indices}
                    pagination={{ pageSize: 20, hideOnSinglePage: true }}
                    columns={[
                      { title: 'Index', dataIndex: 'name' },
                      { title: 'Health', dataIndex: 'health', render: (h: string) => <HealthTag health={h} /> },
                      { title: 'Documents', key: 'docs', align: 'right', render: (_, i) => count(i.top_level_docs ?? i.docs_count) },
                      { title: 'Size', dataIndex: 'store_bytes', align: 'right', render: (v: number) => bytes(v) },
                      { title: 'Created', dataIndex: 'created_at_es', render: (v: string) => ago(v) },
                      {
                        title: 'Lifecycle',
                        key: 'lc',
                        render: (_, i) =>
                          i.lifecycle_error ? (
                            <Tooltip title={i.lifecycle_error}>
                              <Tag color="error" icon={<WarningFilled />}>error</Tag>
                            </Tooltip>
                          ) : (
                            String(i.lifecycle?.phase ?? '–')
                          ),
                      },
                    ]}
                  />
                ),
              },
              { key: 'growth', label: 'Growth', children: <Growth familyId={fam.id} /> },
            ]}
          />
        </Flex>
      )}
    </Drawer>
  )
}
