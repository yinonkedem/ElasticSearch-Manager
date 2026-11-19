import { WarningFilled } from '@ant-design/icons'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Alert, Flex, Input, Select, Switch, Table, Tabs, Tag, Tooltip, Typography } from 'antd'
import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'

import { api, type Family, type FieldHit, unwrap } from '../../api/client'
import { ContentTag, KindTag, ModeTag } from '../../components/CatalogTags'
import { OwnerTag } from '../../components/ProjectTags'
import { useProjects } from '../projects/ProjectsPage'
import { STATUS } from '../../theme/viz'
import { ago, bytes, count } from '../../utils/format'
import { t } from '../../i18n'

const FIELD_LIMIT_WARN = 0.8

function familyLink(id: number, field?: string): string {
  return field ? `/catalog/families/${id}?tab=fields&field=${encodeURIComponent(field)}` : `/catalog/families/${id}`
}

/** Field count against the limit, with conflicts and fields added by dynamic mapping. */
function MappingCell({ family }: { family: Family }) {
  const ratio = family.max_field_count && family.fields_limit ? family.max_field_count / family.fields_limit : 0
  const dynamic = (family.drift as { dynamic?: number } | null)?.dynamic ?? 0
  return (
    <Flex gap={6} align="center" wrap>
      <Tooltip title={family.fields_limit ? t('Limit: {count} fields', { count: count(family.fields_limit) }) : undefined}>
        <span>
          {ratio >= FIELD_LIMIT_WARN && <WarningFilled style={{ color: STATUS.warning, marginInlineEnd: 4 }} aria-label={t('near the field limit')} />}
          {t('{count} fields', { count: String(family.max_field_count ?? '–') })}
        </span>
      </Tooltip>
      {family.conflicts > 0 && (
        <Tooltip title={t('Some fields have different types in different indices')}>
          <Tag color="warning" icon={<WarningFilled />}>
            {family.conflicts > 1 ? t('{count} conflicts', { count: family.conflicts }) : t('1 conflict')}
          </Tag>
        </Tooltip>
      )}
      {dynamic > 0 && (
        <Tooltip title={t('Fields of the newest index that the template does not define (added by dynamic mapping)')}>
          <Tag>{t('{dynamic} dynamic', { dynamic })}</Tag>
        </Tooltip>
      )}
    </Flex>
  )
}

interface Filters {
  environment?: string
  cluster_id?: number
  kind?: string
  index_mode?: string
  content?: string
  q?: string
  include_hidden?: boolean
  project_id?: number
  unowned?: boolean
}

function Families() {
  const navigate = useNavigate()
  const [filters, setFilters] = useState<Filters>({})
  const set = (patch: Partial<Filters>) => setFilters((current) => ({ ...current, ...patch }))
  const fleet = useQuery({ queryKey: ['fleet'], queryFn: async () => unwrap(await api.GET('/api/fleet')) })
  const projects = useProjects()
  const families = useQuery({
    queryKey: ['families', filters],
    queryFn: async (): Promise<Family[]> => unwrap(await api.GET('/api/catalog/families', { params: { query: filters } })),
    placeholderData: keepPreviousData,
  })
  const totals = families.data?.reduce(
    (acc, f) => ({ size: acc.size + f.store_bytes, docs: acc.docs + f.docs_count, indices: acc.indices + f.index_count }),
    { size: 0, docs: 0, indices: 0 },
  )

  return (
    <Flex vertical gap={12}>
      <Flex gap={8} wrap align="center">
        <Select allowClear placeholder={t('Environment')} style={{ width: 150 }}
          options={fleet.data?.map((e) => ({ value: e.slug, label: e.name }))}
          onChange={(v?: string) => set({ environment: v })} />
        <Select allowClear placeholder={t('Cluster')} style={{ width: 170 }}
          options={fleet.data?.flatMap((e) => e.clusters.map((c) => ({ value: c.id, label: c.name })))}
          onChange={(v?: number) => set({ cluster_id: v })} />
        <Select allowClear placeholder={t('Structure')} style={{ width: 150 }}
          options={['data_stream', 'rollover', 'alias', 'template', 'dated', 'standalone'].map((k) => ({ value: k, label: k.replace('_', ' ') }))}
          onChange={(v?: string) => set({ kind: v })} />
        <Select allowClear placeholder={t('Index mode')} style={{ width: 140 }}
          options={['standard', 'logsdb', 'time_series', 'lookup'].map((m) => ({ value: m, label: m }))}
          onChange={(v?: string) => set({ index_mode: v })} />
        <Select allowClear placeholder={t('Content')} style={{ width: 130 }}
          options={['logs', 'metrics', 'traces', 'events', 'search', 'entity', 'vector', 'geo', 'unknown'].map((c) => ({ value: c, label: c }))}
          onChange={(v?: string) => set({ content: v })} />
        <Select allowClear placeholder={t('Owner')} style={{ width: 170 }}
          options={[{ value: -1, label: t('No owner') }, ...(projects.data ?? []).map((p) => ({ value: p.id, label: p.name }))]}
          onChange={(v?: number) => set({ project_id: v && v > 0 ? v : undefined, unowned: v === -1 ? true : undefined })} />
        <Input.Search allowClear placeholder={t('Name contains…')} style={{ width: 220 }} onSearch={(v) => set({ q: v || undefined })} />
        <Flex gap={6} align="center">
          <Switch size="small" onChange={(v) => set({ include_hidden: v })} />{' '}{t('System')}</Flex>
      </Flex>
      {families.isError && <Alert type="error" showIcon title={families.error.message} />}
      {totals && (
        <Typography.Text type="secondary">
          {t('{length} index patterns · {indices} indices · {docs} documents · {size}', { length: families.data?.length, indices: count(totals.indices), docs: count(totals.docs), size: bytes(totals.size) })}
        </Typography.Text>
      )}
      <Table<Family>
        rowKey="id"
        size="middle"
        loading={families.isPending}
        dataSource={families.data}
        style={{ opacity: families.isFetching && !families.isPending ? 0.6 : 1 }}
        pagination={{ pageSize: 50, showSizeChanger: false, hideOnSinglePage: true }}
        onRow={(f) => ({ onClick: () => void navigate(familyLink(f.id)), style: { cursor: 'pointer' } })}
        scroll={{ x: 1100 }}
        locale={{ emptyText: t('No index patterns yet. They appear after the first collection of a cluster.') }}
        columns={[
          {
            title: t('Index pattern'),
            key: 'name',
            render: (_, f) => (
              <Flex vertical gap={2}>
                <Link to={familyLink(f.id)} onClick={(e) => e.stopPropagation()}>
                  <Typography.Text strong>{f.name}</Typography.Text>
                </Link>
                <Flex gap={2} wrap>
                  <KindTag kind={f.kind} />
                  <ModeTag mode={f.index_mode} />
                  <ContentTag content={f.content} />
                </Flex>
              </Flex>
            ),
          },
          {
            title: t('Cluster'),
            key: 'cluster',
            render: (_, f) => (
              <Flex gap={6} align="center">
                <Tag>{f.environment}</Tag>
                {f.cluster}
              </Flex>
            ),
          },
          {
            title: t('Owner'),
            key: 'owner',
            render: (_, f) => <OwnerTag projectId={f.project_id} project={f.project} source={f.owner_source} detail={f.owner_detail} />,
          },
          { title: t('Indices'), dataIndex: 'index_count', align: 'right', sorter: (a, b) => a.index_count - b.index_count },
          { title: t('Documents'), dataIndex: 'docs_count', align: 'right', render: (v: number) => count(v), sorter: (a, b) => a.docs_count - b.docs_count },
          {
            title: t('Size'),
            dataIndex: 'store_bytes',
            align: 'right',
            render: (v: number) => bytes(v),
            sorter: (a, b) => a.store_bytes - b.store_bytes,
            defaultSortOrder: 'descend',
          },
          {
            title: t('Lifecycle'),
            key: 'lifecycle',
            render: (_, f) =>
              f.lifecycle_errors ? (
                <Tag color="error" icon={<WarningFilled />}>
                  {t('{lifecycle_errors} in error', { lifecycle_errors: f.lifecycle_errors })}</Tag>
              ) : (
                <Typography.Text type="secondary">{f.lifecycle_policy ?? 'none'}</Typography.Text>
              ),
          },
          { title: t('Mapping'), key: 'mapping', render: (_, f) => <MappingCell family={f} /> },
          { title: t('Newest index'), dataIndex: 'newest_created_at', render: (v: string) => ago(v) },
        ]}
      />
    </Flex>
  )
}

function FieldSearch() {
  const [name, setName] = useState('')
  const [exact, setExact] = useState(false)
  const hits = useQuery({
    queryKey: ['fields', name, exact],
    enabled: name.length >= 2,
    queryFn: async (): Promise<FieldHit[]> => unwrap(await api.GET('/api/catalog/fields', { params: { query: { name, exact } } })),
  })
  // A field name typed differently across the fleet is worth flagging.
  const typesByPath = new Map<string, Set<string>>()
  hits.data?.forEach((h) => typesByPath.set(h.path, (typesByPath.get(h.path) ?? new Set()).add(h.type)))

  return (
    <Flex vertical gap={12}>
      <Flex gap={12} align="center" wrap>
        <Input.Search allowClear placeholder={t('Field name, e.g. customer_id or user.id')} style={{ width: 340 }}
          onSearch={(v) => setName(v.trim())} enterButton={t('Search')} />
        <Flex gap={6} align="center">
          <Switch size="small" checked={exact} onChange={setExact} />{' '}{t('Exact name')}</Flex>
      </Flex>
      <Typography.Text type="secondary">{t('Searches the mappings of every index in every cluster (field names and types only, never document contents).')}</Typography.Text>
      <Table<FieldHit>
        rowKey={(h) => `${h.path}|${h.type}|${h.cluster_id}|${h.family_id}`}
        size="middle"
        loading={hits.isFetching}
        dataSource={hits.data}
        pagination={{ pageSize: 50, hideOnSinglePage: true }}
        locale={{ emptyText: name ? t('No field matches') : t('Type at least two characters and search') }}
        columns={[
          { title: t('Field'), dataIndex: 'path', render: (p: string) => <Typography.Text code>{p}</Typography.Text> },
          {
            title: t('Type'),
            dataIndex: 'type',
            render: (type: string, h) =>
              (typesByPath.get(h.path)?.size ?? 0) > 1 ? (
                <Tooltip title={t('This field name has different types in different places')}>
                  <Tag color="warning" icon={<WarningFilled style={{ color: STATUS.warning }} />}>{type}</Tag>
                </Tooltip>
              ) : (
                <Tag>{type}</Tag>
              ),
          },
          {
            title: t('Index pattern'),
            key: 'family',
            render: (_, h) => (h.family_id ? <Link to={familyLink(h.family_id, h.path)}>{h.family}</Link> : '–'),
          },
          { title: t('Cluster'), key: 'cluster', render: (_, h) => <Flex gap={6}><Tag>{h.environment}</Tag>{h.cluster}</Flex> },
          { title: t('Indices'), dataIndex: 'indices', align: 'right' },
        ]}
      />
    </Flex>
  )
}

export function CatalogPage() {
  const [params, setParams] = useSearchParams()
  return (
    <>
      <Typography.Title level={2}>{t('Data catalog')}</Typography.Title>
      <Typography.Paragraph type="secondary">{t('Every index pattern in every cluster: what kind of data it holds, how it is stored and managed, and how it is mapped. Built from mappings and settings only.')}</Typography.Paragraph>
      <Tabs
        activeKey={params.get('tab') ?? 'families'}
        onChange={(key) => setParams({ tab: key }, { replace: true })}
        items={[
          { key: 'families', label: t('Index patterns'), children: <Families /> },
          { key: 'fields', label: t('Field search'), children: <FieldSearch /> },
        ]}
      />
    </>
  )
}
