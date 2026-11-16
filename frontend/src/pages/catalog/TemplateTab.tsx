import { useQuery } from '@tanstack/react-query'
import { Alert, Card, Collapse, Descriptions, Empty, Flex, Skeleton, Table, Tag, Tooltip, Typography } from 'antd'

import { api, type FamilyDetail, type TemplateDetail, unwrap } from '../../api/client'

const DYNAMIC: Record<string, string> = {
  true: 'true (default): a document with a new field adds it to the mapping',
  false: 'false: new fields stay in _source only; they cannot be searched',
  strict: 'strict: documents with a field the mapping does not define are rejected',
  runtime: 'runtime: new fields become runtime fields (searchable, computed at query time)',
}

function Paths({ paths, limit = 30 }: { paths: string[]; limit?: number }) {
  return (
    <Flex gap={4} wrap>
      {paths.slice(0, limit).map((p) => (
        <Typography.Text key={p} code>
          {p}
        </Typography.Text>
      ))}
      {paths.length > limit && <Typography.Text type="secondary">and {paths.length - limit} more</Typography.Text>}
    </Flex>
  )
}

/** The match conditions of a dynamic template, in words. */
function conditions(definition: Record<string, unknown>): string {
  const keys = ['match', 'unmatch', 'path_match', 'path_unmatch', 'match_mapping_type', 'unmatch_mapping_type']
  const parts = keys
    .filter((k) => definition[k] !== undefined)
    .map((k) => `${k} ${JSON.stringify(definition[k])}`)
  return parts.join(' · ') || 'every new field'
}

function target(definition: Record<string, unknown>): string {
  const mapping = (definition.mapping ?? definition.runtime) as Record<string, unknown> | undefined
  return mapping?.type ? String(mapping.type) : 'type of the value'
}

export function TemplateTab({ family }: { family: FamilyDetail }) {
  const detail = useQuery({
    queryKey: ['family-template', family.id],
    queryFn: async (): Promise<TemplateDetail> =>
      unwrap(await api.GET('/api/catalog/families/{family_id}/template', { params: { path: { family_id: family.id } } })),
  })
  if (detail.isError) return <Alert type="error" showIcon title={detail.error.message} />
  const t = detail.data
  if (!t) return <Skeleton active />
  if (!t.template) {
    return (
      <Empty
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        description="No index template governs this pattern. Its indices got their mappings when they were created, and from dynamic mapping since."
      />
    )
  }
  const info = t.template as unknown as {
    name: string
    kind: string
    index_patterns: string[]
    priority: number | null
    data_stream: boolean
    builtin: boolean
    managed_by_esm: boolean
    missing_components: string[]
  }
  const summary = t.summary as Record<string, number | undefined>
  const dynamicSetting = t.dynamic === undefined || t.dynamic === null ? 'true' : String(t.dynamic)

  return (
    <Flex vertical gap={16}>
      <Descriptions
        size="small"
        bordered
        column={{ xs: 1, md: 2 }}
        items={[
          {
            key: 'name',
            label: 'Template',
            children: (
              <Flex gap={6} wrap>
                <Typography.Text strong>{info.name}</Typography.Text>
                <Tag>{info.kind === 'legacy_template' ? 'legacy template' : 'index template'}</Tag>
                {info.builtin && <Tag bordered={false}>built-in</Tag>}
                {info.managed_by_esm && <Tag color="blue">managed by ES Manager</Tag>}
              </Flex>
            ),
          },
          { key: 'priority', label: info.kind === 'legacy_template' ? 'Order' : 'Priority', children: info.priority ?? '–' },
          {
            key: 'patterns',
            label: 'Index patterns',
            children: <Paths paths={info.index_patterns ?? []} />,
          },
          { key: 'ds', label: 'Creates data streams', children: info.data_stream ? 'yes' : 'no' },
          {
            key: 'components',
            label: 'Component templates (merged in this order)',
            span: 2,
            children: t.components.length ? (
              <Flex gap={4} wrap>
                {t.components.map((c) => (
                  <Tooltip key={c.name} title={c.exists ? `${c.fields} fields` : 'Does not exist: Elasticsearch skips it'}>
                    <Tag color={c.exists ? undefined : 'default'} bordered={c.exists}>
                      {c.name}
                      {!c.exists && ' (missing)'}
                    </Tag>
                  </Tooltip>
                ))}
              </Flex>
            ) : (
              'none'
            ),
          },
          { key: 'dynamic', label: 'New fields', span: 2, children: DYNAMIC[dynamicSetting] ?? dynamicSetting },
        ]}
      />

      {t.index && (
        <Card size="small" title={`How ${t.index} compares (the newest index)`}>
          <Flex gap={8} wrap align="center">
            <Tag>{summary.template ?? 0} from the template</Tag>
            <Tag color="geekblue">{summary.dynamic_templates ?? 0} from dynamic templates</Tag>
            <Tag color={summary.dynamic ? 'warning' : undefined}>{summary.dynamic ?? 0} added by dynamic mapping</Tag>
            <Tag bordered={false}>{summary.elasticsearch ?? 0} added by Elasticsearch</Tag>
            {Boolean(summary.differs) && <Tag color="warning">{summary.differs} different from the template</Tag>}
            {Boolean(summary.missing) && <Tag>{summary.missing} not in the index yet</Tag>}
          </Flex>
        </Card>
      )}

      {t.dynamic_fields.length > 0 && (
        <Card size="small" title={`Added by dynamic mapping (${t.dynamic_fields.length})`}>
          <Typography.Paragraph type="secondary">
            Documents contained these fields and Elasticsearch guessed their types. Add them to the template (or set
            dynamic to strict or false) so new indices get them on purpose, with the right types: guessed types are how
            type conflicts and mapping explosions start.
          </Typography.Paragraph>
          <Table
            rowKey="path"
            size="small"
            dataSource={t.dynamic_fields}
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
            columns={[
              { title: 'Field', dataIndex: 'path', render: (p: string) => <Typography.Text code>{p}</Typography.Text> },
              { title: 'Guessed type', dataIndex: 'type', render: (v: string) => <Tag>{v}</Tag> },
            ]}
          />
        </Card>
      )}

      {t.dynamic_templates.length > 0 && (
        <Card size="small" title={`Dynamic templates (${t.dynamic_templates.length})`}>
          <Table
            rowKey="name"
            size="small"
            dataSource={t.dynamic_templates}
            pagination={false}
            columns={[
              { title: 'Name', dataIndex: 'name', render: (n: string) => <Typography.Text strong>{n}</Typography.Text> },
              { title: 'Applies to', key: 'when', render: (_, d) => conditions(d.definition) },
              { title: 'Maps to', key: 'type', render: (_, d) => <Tag>{target(d.definition)}</Tag> },
              {
                title: `Fields it created in ${t.index ?? 'the newest index'}`,
                key: 'fields',
                render: (_, d) => (d.fields.length ? <Paths paths={d.fields} limit={8} /> : <Typography.Text type="secondary">none</Typography.Text>),
              },
            ]}
          />
        </Card>
      )}

      {t.differs.length > 0 && (
        <Card size="small" title={`Different from the template (${t.differs.length})`}>
          <Typography.Paragraph type="secondary">
            The template changed after this index was created, or the index mapping was changed directly. New indices
            will follow the template.
          </Typography.Paragraph>
          <Table
            rowKey="path"
            size="small"
            dataSource={t.differs}
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
            columns={[
              { title: 'Field', dataIndex: 'path', render: (p: string) => <Typography.Text code>{p}</Typography.Text> },
              { title: 'Template', dataIndex: 'template', render: (v: string) => <Tag>{v}</Tag> },
              { title: 'Index', dataIndex: 'index', render: (v: string) => <Tag>{v}</Tag> },
              {
                title: 'Settings (template → index)',
                dataIndex: 'settings',
                render: (s: Record<string, { from: unknown; to: unknown }>) =>
                  Object.entries(s ?? {})
                    .map(([k, v]) => `${k}: ${JSON.stringify(v.from) ?? '–'} → ${JSON.stringify(v.to) ?? '–'}`)
                    .join(', ') || '–',
              },
            ]}
          />
        </Card>
      )}

      {t.missing.length > 0 && (
        <Card size="small" title={`In the template, not in this index yet (${t.missing.length})`}>
          <Typography.Paragraph type="secondary">
            The template gained these fields after the index was created; the next index will have them.
          </Typography.Paragraph>
          <Paths paths={t.missing.map((m) => `${m.path} (${m.type})`)} />
        </Card>
      )}

      {info.missing_components.length > 0 && (
        <Alert
          type="info"
          showIcon
          title={`Component template(s) not found: ${info.missing_components.join(', ')}`}
          description="Elasticsearch skips them when they are listed under ignore_missing_component_templates (Elastic's @custom hooks are)."
        />
      )}

      <Collapse
        items={[
          {
            key: 'fields',
            label: `All fields the template defines (${t.fields.length})`,
            children: (
              <Table
                rowKey="path"
                size="small"
                dataSource={t.fields as unknown as { path: string; type: string }[]}
                pagination={{ pageSize: 25, hideOnSinglePage: true }}
                columns={[
                  { title: 'Field', dataIndex: 'path', render: (p: string) => <Typography.Text code>{p}</Typography.Text> },
                  { title: 'Type', dataIndex: 'type', render: (v: string) => <Tag>{v}</Tag> },
                ]}
              />
            ),
          },
        ]}
      />
    </Flex>
  )
}
