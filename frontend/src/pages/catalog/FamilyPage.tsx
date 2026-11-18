import { WarningFilled } from '@ant-design/icons'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Breadcrumb, Card, Col, Descriptions, Flex, Result, Row, Select, Skeleton, Table, Tabs, Tag, Tooltip, Typography } from 'antd'
import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'

import { api, ApiError, type FamilyDetail, type IndexInfo, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { ContentTag, KindTag, ModeTag } from '../../components/CatalogTags'
import { FindingList } from '../../components/Findings'
import { Meter } from '../../components/Meter'
import { OwnerTag } from '../../components/ProjectTags'
import { useProjects } from '../projects/ProjectsPage'
import { HealthTag } from '../../components/StatusTags'
import { ChartCard, type RangeName, RangeSelect, type SeriesResponse } from '../../components/TimeSeriesChart'
import { STATUS } from '../../theme/viz'
import { ago, bytes, count, dateTime, rate } from '../../utils/format'
import { DiskUsageTab } from './DiskUsageTab'
import { FieldsTab } from './FieldsTab'
import { HistoryTab, useFamilyHistory } from './HistoryTab'
import { SamplesTab } from './SamplesTab'
import { TemplateTab } from './TemplateTab'

const FIELD_LIMIT_WARN = 80
const FIELD_LIMIT_CRITICAL = 95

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

function IndicesTab({ family }: { family: FamilyDetail }) {
  const history = useFamilyHistory(family.id)
  const versionOf = new Map(history.data?.versions.map((v) => [v.hash, v.number]))
  return (
    <Table<IndexInfo>
      rowKey="uuid"
      size="small"
      dataSource={family.indices}
      pagination={{ pageSize: 20, hideOnSinglePage: true }}
      scroll={{ x: 900 }}
      columns={[
        { title: 'Index', dataIndex: 'name' },
        { title: 'Health', dataIndex: 'health', render: (h: string) => <HealthTag health={h} /> },
        { title: 'Documents', key: 'docs', align: 'right', render: (_, i) => count(i.top_level_docs ?? i.docs_count) },
        { title: 'Size', dataIndex: 'store_bytes', align: 'right', render: (v: number) => bytes(v) },
        { title: 'Created', dataIndex: 'created_at_es', render: (v: string) => <Tooltip title={dateTime(v)}>{ago(v)}</Tooltip> },
        {
          title: 'Mapping',
          key: 'mapping',
          render: (_, i) => {
            const number = i.mapping_hash ? versionOf.get(i.mapping_hash) : undefined
            return (
              <Flex gap={6} align="center">
                {number && <Tag>v{number}</Tag>}
                <Typography.Text type="secondary">
                  {i.field_count ?? '–'} / {i.fields_limit ?? '–'} fields
                </Typography.Text>
              </Flex>
            )
          },
        },
        {
          title: 'Lifecycle',
          key: 'lc',
          render: (_, i) =>
            i.lifecycle_error ? (
              <Tooltip title={i.lifecycle_error}>
                <Tag color="error" icon={<WarningFilled />}>
                  error
                </Tag>
              </Tooltip>
            ) : (
              String(i.lifecycle?.phase ?? '–')
            ),
        },
      ]}
    />
  )
}

/** Who owns this index pattern; admins can assign it to a project, or let _meta and rules decide again. */
function Owner({ family }: { family: FamilyDetail }) {
  const { hasRole } = useAuth()
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const admin = hasRole('admin')
  const projects = useProjects()
  const set = useMutation({
    mutationFn: async (projectId: number | null) =>
      unwrap(await api.PUT('/api/catalog/families/{family_id}/owner', { params: { path: { family_id: family.id } }, body: { project_id: projectId } })),
    onSuccess: (owner) => {
      void message.success(owner.project ? `Owner: ${owner.project}` : 'No owner')
      for (const key of ['family', 'families', 'unowned', 'projects', 'project']) void queryClient.invalidateQueries({ queryKey: [key] })
    },
    onError: (error) => void message.error(error.message),
  })
  return (
    <Flex gap={6} align="center" wrap>
      <Typography.Text type="secondary">Owner</Typography.Text>
      <OwnerTag projectId={family.project_id} project={family.project} source={family.owner_source} detail={family.owner_detail} />
      {!family.project_id && family.meta_project && (
        <Tooltip title={`Its ${family.meta_source ?? 'template'} _meta names a project that does not exist yet`}>
          <Tag bordered={false}>_meta: {family.meta_project}</Tag>
        </Tooltip>
      )}
      {admin && (
        <Select<number> size="small" style={{ width: 200 }} placeholder="Change owner…" value={null} loading={set.isPending}
          onChange={(value) => set.mutate(value === 0 ? null : value)}
          options={[
            { value: 0, label: 'Decide automatically (_meta, rules)' },
            ...(projects.data ?? []).map((p) => ({ value: p.id, label: p.name })),
          ]} />
      )}
    </Flex>
  )
}

function Warnings({ family }: { family: FamilyDetail }) {
  const conflicts = Object.entries(family.type_conflicts ?? {}) as [string, Record<string, string[]>][]
  const limitPct = family.max_field_count && family.fields_limit ? (100 * family.max_field_count) / family.fields_limit : null
  const dynamic = (family.drift as { dynamic?: number } | null)?.dynamic ?? 0
  return (
    <>
      {limitPct != null && limitPct >= FIELD_LIMIT_WARN && (
        <Alert
          type={limitPct >= FIELD_LIMIT_CRITICAL ? 'error' : 'warning'}
          showIcon
          title={`${count(family.max_field_count)} of ${count(family.fields_limit)} fields used (${Math.round(limitPct)}%)`}
          description="At the limit (index.mapping.total_fields.limit), documents with new fields are rejected. Map the fields explicitly, stop dynamic mapping, or raise the limit on purpose."
        />
      )}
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
      {dynamic > 0 && (
        <Alert
          type="info"
          showIcon
          title={`${dynamic} field(s) of the newest index were added by dynamic mapping, outside the template ${family.template}`}
          description="See the Template tab for the list and what to do about them."
        />
      )}
    </>
  )
}

export function FamilyPage() {
  const { familyId } = useParams()
  const id = Number(familyId)
  const [params, setParams] = useSearchParams()
  const { hasRole } = useAuth()
  const tab = params.get('tab') ?? 'fields'
  const detail = useQuery({
    queryKey: ['family', id],
    enabled: Number.isInteger(id),
    queryFn: async (): Promise<FamilyDetail> =>
      unwrap(await api.GET('/api/catalog/families/{family_id}', { params: { path: { family_id: id } } })),
  })
  const findings = useQuery({
    queryKey: ['family-findings', id],
    enabled: Number.isInteger(id),
    queryFn: async () =>
      unwrap(await api.GET('/api/advisor/families/{family_id}', { params: { path: { family_id: id } } })),
  })

  if (detail.isError) {
    const notFound = detail.error instanceof ApiError && detail.error.status === 404
    return (
      <Result
        status={notFound ? '404' : 'error'}
        title={notFound ? 'Index pattern not found' : 'Could not load this index pattern'}
        subTitle={notFound ? 'It may have been deleted from its cluster.' : detail.error.message}
        extra={<Link to="/catalog">Back to the data catalog</Link>}
      />
    )
  }
  const fam = detail.data
  if (!fam) return <Skeleton active />
  const limitPct = fam.max_field_count && fam.fields_limit ? (100 * fam.max_field_count) / fam.fields_limit : null

  return (
    <Flex vertical gap={16}>
      <Breadcrumb
        items={[
          { title: hasRole('viewer') ? <Link to="/catalog">Data catalog</Link> : <Link to={fam.project_id ? `/projects/${fam.project_id}` : '/'}>{fam.project ?? 'My projects'}</Link> },
          { title: fam.name },
        ]}
      />
      <Flex vertical gap={4}>
        <Typography.Title level={2} style={{ margin: 0 }}>
          {fam.name}
        </Typography.Title>
        <Flex gap={4} wrap align="center">
          <KindTag kind={fam.kind} />
          <ModeTag mode={fam.index_mode} />
          <ContentTag content={fam.content} />
          {fam.ds_type && <Tag>{fam.ds_type}</Tag>}
          <Typography.Text type="secondary" style={{ marginLeft: 4 }}>
            <Typography.Text code>{fam.pattern}</Typography.Text> on{' '}
            {hasRole('viewer') ? <Link to={`/clusters/${fam.cluster_id}`}>{fam.cluster}</Link> : fam.cluster} ({fam.environment})
          </Typography.Text>
        </Flex>
        <Owner family={fam} />
      </Flex>
      {findings.data && findings.data.length > 0 && (
        <Card size="small" title={`Advisor: ${findings.data.length} finding(s)`}>
          <FindingList findings={findings.data} />
        </Card>
      )}
      <Warnings family={fam} />
      <Row gutter={[12, 12]}>
        <Col xs={24} xl={16}>
          <Descriptions
            size="small"
            column={{ xs: 1, md: 2 }}
            bordered
            items={[
              {
                key: 'template',
                label: 'Template',
                children: fam.template_summary
                  ? `${String(fam.template_summary.name)} (priority ${String(fam.template_summary.priority ?? fam.template_summary.order ?? '–')})`
                  : (fam.template ?? 'none'),
              },
              {
                key: 'lifecycle',
                label: 'Lifecycle',
                children: fam.lifecycle_errors ? (
                  <span>
                    <WarningFilled style={{ color: STATUS.critical, marginRight: 4 }} aria-label="error" />
                    {fam.lifecycle_errors} index(es) in error
                  </span>
                ) : (
                  (fam.lifecycle_policy ?? 'none')
                ),
              },
              { key: 'indices', label: 'Indices', children: `${fam.index_count} (${fam.shards} shard${fam.shards === 1 ? '' : 's'})` },
              { key: 'docs', label: 'Documents', children: count(fam.docs_count) },
              { key: 'size', label: 'Size', children: `${bytes(fam.store_bytes)} (${bytes(fam.pri_store_bytes)} primary)` },
              { key: 'versions', label: 'Mapping versions', children: fam.versions },
              { key: 'oldest', label: 'Oldest index', children: dateTime(fam.oldest_created_at) },
              { key: 'newest', label: 'Newest index', children: fam.newest_index ?? '–' },
              { key: 'indexing', label: 'Indexing', children: rate(fam.indexing_rate) },
              { key: 'search', label: 'Search', children: rate(fam.search_rate) },
            ]}
          />
        </Col>
        <Col xs={24} xl={8}>
          <Card size="small">
            <Meter
              label={`Fields: ${count(fam.max_field_count)} of ${count(fam.fields_limit)}`}
              value={limitPct}
              warn={FIELD_LIMIT_WARN}
              critical={FIELD_LIMIT_CRITICAL}
              hint="The fullest index against its index.mapping.total_fields.limit"
            />
          </Card>
        </Col>
      </Row>
      <Tabs
        activeKey={tab}
        onChange={(key) => setParams({ tab: key }, { replace: true })}
        items={[
          { key: 'fields', label: `Fields (${fam.fields.length})`, children: <FieldsTab family={fam} initialQuery={params.get('field') ?? ''} /> },
          { key: 'template', label: 'Template', children: <TemplateTab family={fam} /> },
          { key: 'history', label: `History (${fam.versions} version${fam.versions === 1 ? '' : 's'})`, children: <HistoryTab family={fam} /> },
          { key: 'indices', label: `Indices (${fam.indices.length})`, children: <IndicesTab family={fam} /> },
          { key: 'growth', label: 'Growth', children: <Growth familyId={fam.id} /> },
          { key: 'disk', label: 'Disk usage', children: <DiskUsageTab family={fam} /> },
          // Admins only, and only where this portal's environment turned the viewer on.
          ...((fam.samples as { enabled?: boolean }).enabled && hasRole('admin')
            ? [{ key: 'samples', label: 'Sample documents', children: <SamplesTab family={fam} /> }]
            : []),
        ]}
      />
    </Flex>
  )
}
