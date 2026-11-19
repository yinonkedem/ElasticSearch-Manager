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
import { t, tx } from '../../i18n'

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
      <ChartCard title={t('Size on disk')} area data={metrics.data} fetching={metrics.isFetching} format={bytes}
        lines={[{ field: 'store.bytes', name: t('Size') }]} />
      <ChartCard title={t('Documents')} data={metrics.data} fetching={metrics.isFetching} format={count}
        lines={[{ field: 'docs.count', name: t('Documents') }]} />
      <ChartCard title={t('Indexing rate (documents/s)')} data={metrics.data} fetching={metrics.isFetching} format={rate}
        lines={[{ field: 'indexing.rate', name: t('Indexing') }]} />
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
        { title: t('Index'), dataIndex: 'name' },
        { title: t('Health'), dataIndex: 'health', render: (h: string) => <HealthTag health={h} /> },
        { title: t('Documents'), key: 'docs', align: 'right', render: (_, i) => count(i.top_level_docs ?? i.docs_count) },
        { title: t('Size'), dataIndex: 'store_bytes', align: 'right', render: (v: number) => bytes(v) },
        { title: t('Created'), dataIndex: 'created_at_es', render: (v: string) => <Tooltip title={dateTime(v)}>{ago(v)}</Tooltip> },
        {
          title: t('Mapping'),
          key: 'mapping',
          render: (_, i) => {
            const number = i.mapping_hash ? versionOf.get(i.mapping_hash) : undefined
            return (
              <Flex gap={6} align="center">
                {number && <Tag>v{number}</Tag>}
                <Typography.Text type="secondary">
                  {i.field_count ?? '–'} / {i.fields_limit ?? '–'}{' '}{t('fields')}</Typography.Text>
              </Flex>
            )
          },
        },
        {
          title: t('Lifecycle'),
          key: 'lc',
          render: (_, i) =>
            i.lifecycle_error ? (
              <Tooltip title={i.lifecycle_error}>
                <Tag color="error" icon={<WarningFilled />}>{t('error')}</Tag>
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
      void message.success(owner.project ? t('Owner: {project}', { project: owner.project }) : t('No owner'))
      for (const key of ['family', 'families', 'unowned', 'projects', 'project']) void queryClient.invalidateQueries({ queryKey: [key] })
    },
    onError: (error) => void message.error(error.message),
  })
  return (
    <Flex gap={6} align="center" wrap>
      <Typography.Text type="secondary">{t('Owner')}</Typography.Text>
      <OwnerTag projectId={family.project_id} project={family.project} source={family.owner_source} detail={family.owner_detail} />
      {!family.project_id && family.meta_project && (
        <Tooltip title={t('Its {source} _meta names a project that does not exist yet', { source: family.meta_source ?? 'template' })}>
          <Tag bordered={false}>{t('_meta: {meta_project}', { meta_project: family.meta_project })}</Tag>
        </Tooltip>
      )}
      {admin && (
        <Select<number> size="small" style={{ width: 200 }} placeholder={t('Change owner…')} value={null} loading={set.isPending}
          onChange={(value) => set.mutate(value === 0 ? null : value)}
          options={[
            { value: 0, label: t('Decide automatically (_meta, rules)') },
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
          title={t('{max_field_count} of {fields_limit} fields used ({limitPct}%)', { max_field_count: count(family.max_field_count), fields_limit: count(family.fields_limit), limitPct: Math.round(limitPct) })}
          description={t('At the limit (index.mapping.total_fields.limit), documents with new fields are rejected. Map the fields explicitly, stop dynamic mapping, or raise the limit on purpose.')}
        />
      )}
      {conflicts.length > 0 && (
        <Alert
          type="warning"
          showIcon
          title={t('{length} field(s) have different types in different indices', { length: conflicts.length })}
          description={
            <>
              {conflicts.map(([path, types]) => (
                <div key={path}>
                  <Typography.Text code>{path}</Typography.Text>{' '}
                  {Object.entries(types)
                    .map(([type, indices]) => t('{type} in {count} index(es)', { type, count: indices.length }))
                    .join(', ')}
                </div>
              ))}
              <Typography.Text type="secondary">{t('Searches and Kibana data views across this pattern cannot treat these fields as one type.')}</Typography.Text>
            </>
          }
        />
      )}
      {dynamic > 0 && (
        <Alert
          type="info"
          showIcon
          title={t('{dynamic} field(s) of the newest index were added by dynamic mapping, outside the template {template}', { dynamic, template: family.template })}
          description={t('See the Template tab for the list and what to do about them.')}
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
        title={notFound ? t('Index pattern not found') : t('Could not load this index pattern')}
        subTitle={notFound ? t('It may have been deleted from its cluster.') : detail.error.message}
        extra={<Link to="/catalog">{t('Back to the data catalog')}</Link>}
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
          { title: hasRole('viewer') ? <Link to="/catalog">{t('Data catalog')}</Link> : <Link to={fam.project_id ? `/projects/${fam.project_id}` : '/'}>{fam.project ?? t('My projects')}</Link> },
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
          <Typography.Text type="secondary" style={{ marginInlineStart: 4 }}>
            {tx('{pattern} on {cluster} ({environment})', {
              pattern: <Typography.Text code>{fam.pattern}</Typography.Text>,
              cluster: hasRole('viewer') ? <Link to={`/clusters/${fam.cluster_id}`}>{fam.cluster}</Link> : fam.cluster,
              environment: fam.environment,
            })}
          </Typography.Text>
        </Flex>
        <Owner family={fam} />
      </Flex>
      {findings.data && findings.data.length > 0 && (
        <Card size="small" title={t('Advisor: {length} finding(s)', { length: findings.data.length })}>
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
                label: t('Template'),
                children: fam.template_summary
                  ? t('{name} (priority {priority})', { name: String(fam.template_summary.name), priority: String(fam.template_summary.priority ?? fam.template_summary.order ?? '–') })
                  : (fam.template ?? t('none')),
              },
              {
                key: 'lifecycle',
                label: t('Lifecycle'),
                children: fam.lifecycle_errors ? (
                  <span>
                    <WarningFilled style={{ color: STATUS.critical, marginInlineEnd: 4 }} aria-label={t('error')} />
                    {t('{lifecycle_errors} index(es) in error', { lifecycle_errors: fam.lifecycle_errors })}</span>
                ) : (
                  (fam.lifecycle_policy ?? t('none'))
                ),
              },
              { key: 'indices', label: t('Indices'), children: fam.shards === 1 ? t('{count} (1 shard)', { count: fam.index_count }) : t('{count} ({shards} shards)', { count: fam.index_count, shards: fam.shards }) },
              { key: 'docs', label: t('Documents'), children: count(fam.docs_count) },
              { key: 'size', label: t('Size'), children: t('{store_bytes} ({pri_store_bytes} primary)', { store_bytes: bytes(fam.store_bytes), pri_store_bytes: bytes(fam.pri_store_bytes) }) },
              { key: 'versions', label: t('Mapping versions'), children: fam.versions },
              { key: 'oldest', label: t('Oldest index'), children: dateTime(fam.oldest_created_at) },
              { key: 'newest', label: t('Newest index'), children: fam.newest_index ?? '–' },
              { key: 'indexing', label: t('Indexing'), children: rate(fam.indexing_rate) },
              { key: 'search', label: t('Search'), children: rate(fam.search_rate) },
            ]}
          />
        </Col>
        <Col xs={24} xl={8}>
          <Card size="small">
            <Meter
              label={t('Fields: {max_field_count} of {fields_limit}', { max_field_count: count(fam.max_field_count), fields_limit: count(fam.fields_limit) })}
              value={limitPct}
              warn={FIELD_LIMIT_WARN}
              critical={FIELD_LIMIT_CRITICAL}
              hint={t('The fullest index against its index.mapping.total_fields.limit')}
            />
          </Card>
        </Col>
      </Row>
      <Tabs
        activeKey={tab}
        onChange={(key) => setParams({ tab: key }, { replace: true })}
        items={[
          { key: 'fields', label: t('Fields ({length})', { length: fam.fields.length }), children: <FieldsTab family={fam} initialQuery={params.get('field') ?? ''} /> },
          { key: 'template', label: t('Template'), children: <TemplateTab family={fam} /> },
          { key: 'history', label: fam.versions === 1 ? t('History (1 version)') : t('History ({count} versions)', { count: fam.versions }), children: <HistoryTab family={fam} /> },
          { key: 'indices', label: t('Indices ({length})', { length: fam.indices.length }), children: <IndicesTab family={fam} /> },
          { key: 'growth', label: t('Growth'), children: <Growth familyId={fam.id} /> },
          { key: 'disk', label: t('Disk usage'), children: <DiskUsageTab family={fam} /> },
          // Admins only, and only where this portal's environment turned the viewer on.
          ...((fam.samples as { enabled?: boolean }).enabled && hasRole('admin')
            ? [{ key: 'samples', label: t('Sample documents'), children: <SamplesTab family={fam} /> }]
            : []),
        ]}
      />
    </Flex>
  )
}
