import { WarningFilled } from '@ant-design/icons'
import { Button, Flex, Input, Segmented, Table, Tag, Tooltip, Tree, Typography } from 'antd'
import type { DataNode } from 'antd/es/tree'
import { type ReactNode, useMemo, useState } from 'react'

import type { FamilyDetail, FieldInfo } from '../../api/client'
import { OriginTag } from '../../components/CatalogTags'
import { MappingJson } from '../../components/MappingJson'
import { STATUS } from '../../theme/viz'
import { count, dateTime } from '../../utils/format'
import { t } from '../../i18n'

const CONTAINERS = new Set(['object', 'nested'])

type Show = 'all' | 'dynamic' | 'unused' | 'conflicts'

function unused(field: FieldInfo): boolean {
  return !CONTAINERS.has(field.type) && field.usage != null && !field.usage.any
}

function UsageCell({ field, since }: { field: FieldInfo; since: string | null | undefined }) {
  if (CONTAINERS.has(field.type)) return <Typography.Text type="secondary">–</Typography.Text>
  if (!field.usage) {
    return (
      <Tooltip title={t('Collected every hour from the newest indices of this pattern')}>
        <Typography.Text type="secondary">–</Typography.Text>
      </Tooltip>
    )
  }
  const usage = field.usage
  if (!usage.any) {
    return (
      <Tooltip title={t('No search touched this field since {since}', { since: dateTime(since) })}>
        <Typography.Text type="secondary">{t('not used')}</Typography.Text>
      </Tooltip>
    )
  }
  const how = [
    usage.search ? t('searched in the index {count}', { count: count(usage.search) }) : '',
    usage.doc_values ? t('read from doc values {count}', { count: count(usage.doc_values) }) : '',
    usage.stored ? t('stored fields {count}', { count: count(usage.stored) }) : '',
    usage.knn ? t('vector search {count}', { count: count(usage.knn) }) : '',
  ].filter(Boolean)
  return (
    <Tooltip title={t('{value} (since {since})', { value: how.join(' · '), since: dateTime(since) })}>
      <span>{count(usage.any)}</span>
    </Tooltip>
  )
}

function ConflictMark() {
  return (
    <Tooltip title={t('Typed differently in other indices of this pattern')}>
      <WarningFilled style={{ color: STATUS.warning }} aria-label={t('type conflict')} />
    </Tooltip>
  )
}

function TreeTitle({ name, field, since }: { name: string; field: FieldInfo; since: string | null | undefined }) {
  return (
    <Flex gap={6} align="center" wrap>
      <Typography.Text code>{name}</Typography.Text>
      <Tag>{field.type}</Tag>
      <OriginTag origin={field.origin} />
      {field.conflict && <ConflictMark />}
      {!CONTAINERS.has(field.type) && field.usage && (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          <UsageCell field={field} since={since} />
        </Typography.Text>
      )}
    </Flex>
  )
}

/** Objects hold their properties; a leaf field holds its multi-fields (name.keyword). */
function buildTree(fields: FieldInfo[], since: string | null | undefined): DataNode[] {
  const roots: DataNode[] = []
  const nodes = new Map<string, DataNode & { children: DataNode[] }>()
  for (const field of [...fields].sort((a, b) => a.path.localeCompare(b.path))) {
    const cut = field.path.lastIndexOf('.')
    const parent = cut > 0 ? nodes.get(field.path.slice(0, cut)) : undefined
    const name = parent ? field.path.slice(cut + 1) : field.path
    const node: DataNode & { children: DataNode[] } = {
      key: field.path,
      title: <TreeTitle name={name} field={field} since={since} />,
      children: [],
    }
    nodes.set(field.path, node)
    ;(parent ? parent.children : roots).push(node)
  }
  for (const node of nodes.values()) {
    if (node.children.length === 0) {
      node.isLeaf = true
      delete (node as DataNode).children
    }
  }
  return roots
}

export function FieldsTab({ family, initialQuery = '' }: { family: FamilyDetail; initialQuery?: string }) {
  const [show, setShow] = useState<Show>('all')
  const [query, setQuery] = useState(initialQuery)
  const [view, setView] = useState<'table' | 'tree'>('table')
  const [json, setJson] = useState(false)
  const since = family.field_usage_since
  const fields = family.fields

  const counts = {
    dynamic: fields.filter((f) => f.origin === 'dynamic').length,
    unused: fields.filter(unused).length,
    conflicts: fields.filter((f) => f.conflict).length,
  }
  const shown = fields.filter(
    (f) =>
      (show === 'all' ||
        (show === 'dynamic' && f.origin === 'dynamic') ||
        (show === 'unused' && unused(f)) ||
        (show === 'conflicts' && f.conflict)) &&
      f.path.toLowerCase().includes(query.trim().toLowerCase()),
  )
  const tree = useMemo(() => buildTree(shown, since), [shown, since])
  const hasTemplate = fields.some((f) => f.origin != null)
  const hasUsage = fields.some((f) => f.usage != null)
  // Synthetic _source rebuilds returned documents from doc values: every returned field counts as read.
  const syntheticSource = family.index_mode === 'logsdb' || family.index_mode === 'time_series'

  const options: { value: Show; label: ReactNode }[] = [{ value: 'all', label: t('All ({length})', { length: fields.length }) }]
  if (hasTemplate) options.push({ value: 'dynamic', label: t('Added dynamically ({dynamic})', { dynamic: counts.dynamic }) })
  if (hasUsage) options.push({ value: 'unused', label: t('Not used ({unused})', { unused: counts.unused }) })
  if (counts.conflicts) options.push({ value: 'conflicts', label: t('Conflicts ({conflicts})', { conflicts: counts.conflicts }) })

  if (fields.length === 0) {
    return <Typography.Text type="secondary">{t('No mapping yet: the indices of this pattern have no fields.')}</Typography.Text>
  }
  return (
    <Flex vertical gap={12}>
      <Typography.Text type="secondary">{t('The mapping of the newest index, {newest_index}.', { newest_index: family.newest_index })}{hasUsage && ` ${t('Use counts are searches that read each field since {since}.', { since: dateTime(since) })}`}
        {hasUsage &&
          syntheticSource &&
          ` ${t('This pattern rebuilds _source from doc values, so returning a document counts as reading all its fields: "not used" fields were not even returned, and the doc values count includes results shown.')}`}
      </Typography.Text>
      <Flex gap={8} wrap align="center" justify="space-between">
        <Flex gap={8} wrap align="center">
          <Segmented<Show> value={show} onChange={setShow} options={options} />
          <Input.Search allowClear placeholder={t('Field name…')} style={{ width: 220 }} defaultValue={initialQuery}
            onSearch={setQuery} onChange={(e) => setQuery(e.target.value)} />
        </Flex>
        <Flex gap={8}>
          <Segmented<'table' | 'tree'> value={view} onChange={setView}
            options={[{ value: 'table', label: t('Table') }, { value: 'tree', label: t('Tree') }]} />
          <Button onClick={() => setJson(true)} disabled={!family.newest_mapping}>{t('Mapping JSON')}</Button>
        </Flex>
      </Flex>
      {view === 'tree' ? (
        <Tree treeData={tree} selectable={false} defaultExpandAll={shown.length <= 300} blockNode />
      ) : (
        <Table<FieldInfo>
          rowKey="path"
          size="small"
          dataSource={shown}
          pagination={{ pageSize: 50, hideOnSinglePage: true, showSizeChanger: false }}
          locale={{ emptyText: t('No field matches') }}
          columns={[
            {
              title: t('Field'),
              dataIndex: 'path',
              render: (p: string, f) => (
                <Flex gap={6} align="center">
                  <Typography.Text code>{p}</Typography.Text>
                  {f.conflict && <ConflictMark />}
                </Flex>
              ),
            },
            { title: t('Type'), dataIndex: 'type', render: (type: string) => <Tag>{type}</Tag> },
            ...(hasTemplate
              ? [{ title: t('Origin'), key: 'origin', render: (_: unknown, f: FieldInfo) => <OriginTag origin={f.origin} /> }]
              : []),
            ...(hasUsage
              ? [
                  {
                    title: t('Used'),
                    key: 'usage',
                    align: 'right' as const,
                    sorter: (a: FieldInfo, b: FieldInfo) => (a.usage?.any ?? -1) - (b.usage?.any ?? -1),
                    render: (_: unknown, f: FieldInfo) => <UsageCell field={f} since={since} />,
                  },
                ]
              : []),
            {
              title: t('Settings'),
              dataIndex: 'params',
              render: (params: Record<string, unknown>) => (
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {Object.entries(params ?? {})
                    .map(([k, v]) => `${k}: ${JSON.stringify(v)}`)
                    .join(', ')}
                </Typography.Text>
              ),
            },
          ]}
        />
      )}
      <MappingJson hash={json ? (family.newest_mapping ?? null) : null} title={t('Mapping of {newest_index}', { newest_index: family.newest_index })}
        onClose={() => setJson(false)} />
    </Flex>
  )
}
