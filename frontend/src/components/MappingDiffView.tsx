import { Flex, Table, Tag, Typography } from 'antd'
import { msg, t } from '../i18n'

interface Change {
  added?: { path: string; type: string }[]
  removed?: { path: string; type: string }[]
  retyped?: { path: string; from: string; to: string }[]
  changed?: { path: string; type: string; settings: Record<string, { from: unknown; to: unknown }> }[]
}

interface Row {
  path: string
  what: 'added' | 'removed' | 'retyped' | 'changed'
  before: string
  after: string
}

const LABEL: Record<Row['what'], { text: string; color?: string }> = {
  added: { text: msg('added'), color: 'success' },
  removed: { text: msg('removed'), color: 'error' },
  retyped: { text: msg('type changed'), color: 'warning' },
  changed: { text: msg('settings changed') },
}

function settings(value: unknown): string {
  return value === undefined || value === null ? '–' : JSON.stringify(value)
}

/** A field-level mapping change: added, removed, re-typed fields and changed field settings. */
export function MappingDiffView({ change, empty = t('No field changed') }: { change: Change | null | undefined; empty?: string }) {
  const rows: Row[] = [
    ...(change?.added ?? []).map((f) => ({ path: f.path, what: 'added' as const, before: '', after: f.type })),
    ...(change?.removed ?? []).map((f) => ({ path: f.path, what: 'removed' as const, before: f.type, after: '' })),
    ...(change?.retyped ?? []).map((f) => ({ path: f.path, what: 'retyped' as const, before: f.from, after: f.to })),
    ...(change?.changed ?? []).flatMap((f) =>
      Object.entries(f.settings).map(([key, v]) => ({
        path: `${f.path} (${key})`,
        what: 'changed' as const,
        before: settings(v.from),
        after: settings(v.to),
      })),
    ),
  ]
  if (rows.length === 0) return <Typography.Text type="secondary">{empty}</Typography.Text>
  return (
    <Table<Row>
      rowKey={(r) => `${r.what}:${r.path}`}
      size="small"
      dataSource={rows}
      pagination={{ pageSize: 20, hideOnSinglePage: true }}
      columns={[
        { title: t('Field'), dataIndex: 'path', render: (p: string) => <Typography.Text code>{p}</Typography.Text> },
        {
          title: t('Change'),
          dataIndex: 'what',
          width: 150,
          render: (w: Row['what']) => <Tag color={LABEL[w].color}>{t(LABEL[w].text)}</Tag>,
        },
        {
          title: t('Before → after'),
          key: 'values',
          render: (_, r) => (
            <Flex gap={6} align="center" wrap>
              {r.before && <Typography.Text delete={r.what === 'removed'}>{r.before}</Typography.Text>}
              {r.before && r.after && <span aria-hidden>→</span>}
              {r.after && <Typography.Text strong>{r.after}</Typography.Text>}
            </Flex>
          ),
        },
      ]}
    />
  )
}
