import { useQuery } from '@tanstack/react-query'
import { Alert, Card, Collapse, Descriptions, Empty, Flex, Skeleton, Table, Tag, Tooltip, Typography } from 'antd'

import { api, type FamilyDetail, type TemplateDetail, unwrap } from '../../api/client'
import { msg, t } from '../../i18n'

const DYNAMIC: Record<string, string> = {
  true: msg('true (default): a document with a new field adds it to the mapping'),
  false: msg('false: new fields stay in _source only; they cannot be searched'),
  strict: msg('strict: documents with a field the mapping does not define are rejected'),
  runtime: msg('runtime: new fields become runtime fields (searchable, computed at query time)'),
}

function Paths({ paths, limit = 30 }: { paths: string[]; limit?: number }) {
  return (
    <Flex gap={4} wrap>
      {paths.slice(0, limit).map((p) => (
        <Typography.Text key={p} code>
          {p}
        </Typography.Text>
      ))}
      {paths.length > limit && <Typography.Text type="secondary">{t('and {count} more', { count: paths.length - limit })}</Typography.Text>}
    </Flex>
  )
}

/** The match conditions of a dynamic template, in words. */
function conditions(definition: Record<string, unknown>): string {
  const keys = ['match', 'unmatch', 'path_match', 'path_unmatch', 'match_mapping_type', 'unmatch_mapping_type']
  const parts = keys
    .filter((k) => definition[k] !== undefined)
    .map((k) => `${k} ${JSON.stringify(definition[k])}`)
  return parts.join(' · ') || t('every new field')
}

function target(definition: Record<string, unknown>): string {
  const mapping = (definition.mapping ?? definition.runtime) as Record<string, unknown> | undefined
  return mapping?.type ? String(mapping.type) : t('type of the value')
}

export function TemplateTab({ family }: { family: FamilyDetail }) {
  const detail = useQuery({
    queryKey: ['family-template', family.id],
    queryFn: async (): Promise<TemplateDetail> =>
      unwrap(await api.GET('/api/catalog/families/{family_id}/template', { params: { path: { family_id: family.id } } })),
  })
  if (detail.isError) return <Alert type="error" showIcon title={detail.error.message} />
  const tpl = detail.data
  if (!tpl) return <Skeleton active />
  if (!tpl.template) {
    return (
      <Empty
        image={Empty.PRESENTED_IMAGE_SIMPLE}
        description={t('No index template governs this pattern. Its indices got their mappings when they were created, and from dynamic mapping since.')}
      />
    )
  }
  const info = tpl.template as unknown as {
    name: string
    kind: string
    index_patterns: string[]
    priority: number | null
    data_stream: boolean
    builtin: boolean
    managed_by_esm: boolean
    missing_components: string[]
  }
  const summary = tpl.summary as Record<string, number | undefined>
  const dynamicSetting = tpl.dynamic === undefined || tpl.dynamic === null ? 'true' : String(tpl.dynamic)

  return (
    <Flex vertical gap={16}>
      <Descriptions
        size="small"
        bordered
        column={{ xs: 1, md: 2 }}
        items={[
          {
            key: 'name',
            label: t('Template'),
            children: (
              <Flex gap={6} wrap>
                <Typography.Text strong>{info.name}</Typography.Text>
                <Tag>{info.kind === 'legacy_template' ? t('legacy template') : t('index template')}</Tag>
                {info.builtin && <Tag bordered={false}>{t('built-in')}</Tag>}
                {info.managed_by_esm && <Tag color="blue">{t('managed by ES Manager')}</Tag>}
              </Flex>
            ),
          },
          { key: 'priority', label: info.kind === 'legacy_template' ? t('Order') : t('Priority'), children: info.priority ?? '–' },
          {
            key: 'patterns',
            label: t('Index patterns'),
            children: <Paths paths={info.index_patterns ?? []} />,
          },
          { key: 'ds', label: t('Creates data streams'), children: info.data_stream ? t('yes') : t('no') },
          {
            key: 'components',
            label: t('Component templates (merged in this order)'),
            span: 2,
            children: tpl.components.length ? (
              <Flex gap={4} wrap>
                {tpl.components.map((c) => (
                  <Tooltip key={c.name} title={c.exists ? t('{count} fields', { count: String(c.fields) }) : t('Does not exist: Elasticsearch skips it')}>
                    <Tag color={c.exists ? undefined : 'default'} bordered={c.exists}>
                      {c.name}
                      {!c.exists && ` (${t('missing')})`}
                    </Tag>
                  </Tooltip>
                ))}
              </Flex>
            ) : (
              'none'
            ),
          },
          { key: 'dynamic', label: t('New fields'), span: 2, children: DYNAMIC[dynamicSetting] ? t(DYNAMIC[dynamicSetting] ?? '') : dynamicSetting },
        ]}
      />

      {tpl.index && (
        <Card size="small" title={t('How {index} compares (the newest index)', { index: tpl.index })}>
          <Flex gap={8} wrap align="center">
            <Tag>{summary.template ?? 0}{' '}{t('from the template')}</Tag>
            <Tag color="geekblue">{summary.dynamic_templates ?? 0}{' '}{t('from dynamic templates')}</Tag>
            <Tag color={summary.dynamic ? 'warning' : undefined}>{summary.dynamic ?? 0}{' '}{t('added by dynamic mapping')}</Tag>
            <Tag bordered={false}>{summary.elasticsearch ?? 0}{' '}{t('added by Elasticsearch')}</Tag>
            {Boolean(summary.differs) && <Tag color="warning">{t('{differs} different from the template', { differs: summary.differs })}</Tag>}
            {Boolean(summary.missing) && <Tag>{t('{missing} not in the index yet', { missing: summary.missing })}</Tag>}
          </Flex>
        </Card>
      )}

      {tpl.dynamic_fields.length > 0 && (
        <Card size="small" title={t('Added by dynamic mapping ({length})', { length: tpl.dynamic_fields.length })}>
          <Typography.Paragraph type="secondary">{t('Documents contained these fields and Elasticsearch guessed their types. Add them to the template (or set dynamic to strict or false) so new indices get them on purpose, with the right types: guessed types are how type conflicts and mapping explosions start.')}</Typography.Paragraph>
          <Table
            rowKey="path"
            size="small"
            dataSource={tpl.dynamic_fields}
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
            columns={[
              { title: t('Field'), dataIndex: 'path', render: (p: string) => <Typography.Text code>{p}</Typography.Text> },
              { title: t('Guessed type'), dataIndex: 'type', render: (v: string) => <Tag>{v}</Tag> },
            ]}
          />
        </Card>
      )}

      {tpl.dynamic_templates.length > 0 && (
        <Card size="small" title={t('Dynamic templates ({length})', { length: tpl.dynamic_templates.length })}>
          <Table
            rowKey="name"
            size="small"
            dataSource={tpl.dynamic_templates}
            pagination={false}
            columns={[
              { title: t('Name'), dataIndex: 'name', render: (n: string) => <Typography.Text strong>{n}</Typography.Text> },
              { title: t('Applies to'), key: 'when', render: (_, d) => conditions(d.definition) },
              { title: t('Maps to'), key: 'type', render: (_, d) => <Tag>{target(d.definition)}</Tag> },
              {
                title: tpl.index ? t('Fields it created in {index}', { index: tpl.index }) : t('Fields it created in the newest index'),
                key: 'fields',
                render: (_, d) => (d.fields.length ? <Paths paths={d.fields} limit={8} /> : <Typography.Text type="secondary">{t('none')}</Typography.Text>),
              },
            ]}
          />
        </Card>
      )}

      {tpl.differs.length > 0 && (
        <Card size="small" title={t('Different from the template ({length})', { length: tpl.differs.length })}>
          <Typography.Paragraph type="secondary">{t('The template changed after this index was created, or the index mapping was changed directly. New indices will follow the template.')}</Typography.Paragraph>
          <Table
            rowKey="path"
            size="small"
            dataSource={tpl.differs}
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
            columns={[
              { title: t('Field'), dataIndex: 'path', render: (p: string) => <Typography.Text code>{p}</Typography.Text> },
              { title: t('Template'), dataIndex: 'template', render: (v: string) => <Tag>{v}</Tag> },
              { title: t('Index'), dataIndex: 'index', render: (v: string) => <Tag>{v}</Tag> },
              {
                title: t('Settings (template → index)'),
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

      {tpl.missing.length > 0 && (
        <Card size="small" title={t('In the template, not in this index yet ({length})', { length: tpl.missing.length })}>
          <Typography.Paragraph type="secondary">{t('The template gained these fields after the index was created; the next index will have them.')}</Typography.Paragraph>
          <Paths paths={tpl.missing.map((m) => `${m.path} (${m.type})`)} />
        </Card>
      )}

      {info.missing_components.length > 0 && (
        <Alert
          type="info"
          showIcon
          title={t('Component template(s) not found: {value}', { value: info.missing_components.join(', ') })}
          description={t("Elasticsearch skips them when they are listed under ignore_missing_component_templates (Elastic's @custom hooks are).")}
        />
      )}

      <Collapse
        items={[
          {
            key: 'fields',
            label: t('All fields the template defines ({length})', { length: tpl.fields.length }),
            children: (
              <Table
                rowKey="path"
                size="small"
                dataSource={tpl.fields as unknown as { path: string; type: string }[]}
                pagination={{ pageSize: 25, hideOnSinglePage: true }}
                columns={[
                  { title: t('Field'), dataIndex: 'path', render: (p: string) => <Typography.Text code>{p}</Typography.Text> },
                  { title: t('Type'), dataIndex: 'type', render: (v: string) => <Tag>{v}</Tag> },
                ]}
              />
            ),
          },
        ]}
      />
    </Flex>
  )
}
