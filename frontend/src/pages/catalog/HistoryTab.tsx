import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Card, Collapse, Empty, Flex, Modal, Select, Skeleton, Table, Tag, Tooltip, Typography } from 'antd'
import { useState } from 'react'

import {
  api,
  type ChangeEvent,
  type FamilyDetail,
  type FamilyHistory,
  type MappingChange,
  type MappingVersion,
  unwrap,
} from '../../api/client'
import { MappingDiffView } from '../../components/MappingDiffView'
import { MappingJson } from '../../components/MappingJson'
import { SeverityTag } from '../../components/StatusTags'
import { SERIES, INK } from '../../theme/viz'
import { ago, dateTime } from '../../utils/format'
import { t } from '../../i18n'

export function useFamilyHistory(familyId: number) {
  return useQuery({
    queryKey: ['family-history', familyId],
    queryFn: async (): Promise<FamilyHistory> =>
      unwrap(await api.GET('/api/catalog/families/{family_id}/history', { params: { path: { family_id: familyId } } })),
  })
}

function Compare({ pair, onClose }: { pair: [MappingVersion, MappingVersion] | null; onClose: () => void }) {
  const [older, newer] = pair ?? [null, null]
  const diff = useQuery({
    queryKey: ['mapping-diff', older?.hash, newer?.hash],
    enabled: pair !== null,
    staleTime: Infinity,
    queryFn: async (): Promise<MappingChange> =>
      unwrap(await api.GET('/api/catalog/mapping-diff', { params: { query: { old: older?.hash ?? '', new: newer?.hash ?? '' } } })),
  })
  return (
    <Modal open={pair !== null} onCancel={onClose} footer={null} width={760}
      title={older && newer ? t('Version {older} → version {newer}', { older: older.number, newer: newer.number }) : ''}>
      {diff.isError && <Alert type="error" showIcon title={diff.error.message} />}
      {diff.isPending ? <Skeleton active /> : <MappingDiffView change={diff.data?.change} empty={t('The two versions have the same fields.')} />}
    </Modal>
  )
}

function VersionCard({
  version,
  others,
  onShow,
  onCompare,
}: {
  version: MappingVersion
  others: MappingVersion[]
  onShow: () => void
  onCompare: (other: MappingVersion) => void
}) {
  const inUse = version.indices > 0
  return (
    <Card size="small" style={{ borderInlineStart: `4px solid ${inUse ? SERIES[0] : INK.baseline}` }}>
      <Flex vertical gap={6}>
        <Flex gap={8} align="center" wrap>
          <Typography.Text strong>{t('Version {number}', { number: version.number })}</Typography.Text>
          {inUse ? (
            <Tag color="blue">{version.indices === 1 ? t('used by 1 index') : t('used by {count} indices', { count: version.indices })}
            </Tag>
          ) : (
            <Tooltip title={t('Last seen {last_seen_at}', { last_seen_at: dateTime(version.last_seen_at) })}>
              <Tag>{t('no longer used')}</Tag>
            </Tooltip>
          )}
          <Typography.Text type="secondary">{t('{count} fields', { count: String(version.field_count ?? '–') })}</Typography.Text>
        </Flex>
        <Typography.Text type="secondary">
          {version.first_index_created_at
            ? t('First seen {when} in {index} (created {created})', { when: dateTime(version.first_seen_at), index: version.first_index, created: dateTime(version.first_index_created_at) })
            : t('First seen {when} in {index}', { when: dateTime(version.first_seen_at), index: version.first_index })}
        </Typography.Text>
        {version.summary && <Typography.Text>{version.summary}</Typography.Text>}
        {version.change && (
          <Collapse
            ghost
            size="small"
            items={[
              {
                key: 'diff',
                label: t('What changed from version {value}', { value: version.number - 1 }),
                children: <MappingDiffView change={version.change as never} />,
              },
            ]}
          />
        )}
        <Flex gap={8} wrap>
          <Button size="small" onClick={onShow}>{t('View mapping')}</Button>
          {others.length > 0 && (
            <Select<string>
              size="small"
              placeholder={t('Compare with…')}
              style={{ width: 170 }}
              value={null}
              options={others.map((o) => ({ value: o.hash, label: t('version {number}', { number: o.number }) }))}
              onChange={(hash) => {
                const other = others.find((o) => o.hash === hash)
                if (other) onCompare(other)
              }}
            />
          )}
        </Flex>
      </Flex>
    </Card>
  )
}

function EventDetails({ event }: { event: ChangeEvent }) {
  const details = event.details as Record<string, unknown>
  if (event.kind === 'index.mapping_changed') return <MappingDiffView change={details as never} />
  if (details.mapping) return <MappingDiffView change={details.mapping as never} />
  return <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap' }}>{JSON.stringify(details, null, 2)}</pre>
}

export function HistoryTab({ family }: { family: FamilyDetail }) {
  const history = useFamilyHistory(family.id)
  const [shown, setShown] = useState<MappingVersion | null>(null)
  const [pair, setPair] = useState<[MappingVersion, MappingVersion] | null>(null)
  if (history.isError) return <Alert type="error" showIcon title={history.error.message} />
  if (!history.data) return <Skeleton active />
  const versions = [...history.data.versions].reverse() // newest first
  const events = history.data.events

  return (
    <Flex vertical gap={16}>
      <Typography.Text type="secondary">{t('Every distinct mapping the indices of this pattern have had since ES Manager started watching, with what changed from one version to the next. Versions stay listed after their indices are deleted.')}</Typography.Text>
      {versions.length === 0 ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('No mapping recorded yet: it appears after the next collection.')} />
      ) : (
        versions.map((v) => (
          <VersionCard
            key={v.hash}
            version={v}
            others={versions.filter((o) => o.hash !== v.hash)}
            onShow={() => setShown(v)}
            onCompare={(other) => setPair(other.number < v.number ? [other, v] : [v, other])}
          />
        ))
      )}
      <Typography.Title level={5} style={{ margin: '8px 0 0' }}>{t('Changes to these indices and their template')}</Typography.Title>
      <Table<ChangeEvent>
        rowKey="id"
        size="small"
        dataSource={events}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        locale={{ emptyText: t('No changes recorded yet.') }}
        expandable={{
          rowExpandable: (row) => Object.keys(row.details ?? {}).length > 0,
          expandedRowRender: (row) => <EventDetails event={row} />,
        }}
        columns={[
          { title: t('When'), dataIndex: 'ts', width: 110, render: (ts: string) => <Tooltip title={dateTime(ts)}>{ago(ts)}</Tooltip> },
          { title: t('Severity'), dataIndex: 'severity', width: 110, render: (s: string) => <SeverityTag severity={s} /> },
          {
            title: t('Change'),
            key: 'change',
            render: (_, row) => (
              <Flex vertical gap={2}>
                <Typography.Text>{row.summary}</Typography.Text>
                <Typography.Text type="secondary" style={{ fontSize: 12, fontFamily: 'monospace' }}>
                  {row.kind}
                </Typography.Text>
              </Flex>
            ),
          },
        ]}
      />
      <MappingJson hash={shown?.hash ?? null} title={shown ? t('Mapping version {number}', { number: shown.number }) : ''} onClose={() => setShown(null)} />
      <Compare pair={pair} onClose={() => setPair(null)} />
    </Flex>
  )
}
