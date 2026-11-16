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
      title={older && newer ? `Version ${older.number} → version ${newer.number}` : ''}>
      {diff.isError && <Alert type="error" showIcon title={diff.error.message} />}
      {diff.isPending ? <Skeleton active /> : <MappingDiffView change={diff.data?.change} empty="The two versions have the same fields." />}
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
    <Card size="small" style={{ borderLeft: `4px solid ${inUse ? SERIES[0] : INK.baseline}` }}>
      <Flex vertical gap={6}>
        <Flex gap={8} align="center" wrap>
          <Typography.Text strong>Version {version.number}</Typography.Text>
          {inUse ? (
            <Tag color="blue">
              used by {version.indices} {version.indices === 1 ? 'index' : 'indices'}
            </Tag>
          ) : (
            <Tooltip title={`Last seen ${dateTime(version.last_seen_at)}`}>
              <Tag>no longer used</Tag>
            </Tooltip>
          )}
          <Typography.Text type="secondary">{version.field_count ?? '–'} fields</Typography.Text>
        </Flex>
        <Typography.Text type="secondary">
          First seen {dateTime(version.first_seen_at)} in {version.first_index}
          {version.first_index_created_at ? ` (created ${dateTime(version.first_index_created_at)})` : ''}
        </Typography.Text>
        {version.summary && <Typography.Text>{version.summary}</Typography.Text>}
        {version.change && (
          <Collapse
            ghost
            size="small"
            items={[
              {
                key: 'diff',
                label: `What changed from version ${version.number - 1}`,
                children: <MappingDiffView change={version.change as never} />,
              },
            ]}
          />
        )}
        <Flex gap={8} wrap>
          <Button size="small" onClick={onShow}>
            View mapping
          </Button>
          {others.length > 0 && (
            <Select<string>
              size="small"
              placeholder="Compare with…"
              style={{ width: 170 }}
              value={null}
              options={others.map((o) => ({ value: o.hash, label: `version ${o.number}` }))}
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
      <Typography.Text type="secondary">
        Every distinct mapping the indices of this pattern have had since ES Manager started watching, with what changed
        from one version to the next. Versions stay listed after their indices are deleted.
      </Typography.Text>
      {versions.length === 0 ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No mapping recorded yet: it appears after the next collection." />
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
      <Typography.Title level={5} style={{ margin: '8px 0 0' }}>
        Changes to these indices and their template
      </Typography.Title>
      <Table<ChangeEvent>
        rowKey="id"
        size="small"
        dataSource={events}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        locale={{ emptyText: 'No changes recorded yet.' }}
        expandable={{
          rowExpandable: (row) => Object.keys(row.details ?? {}).length > 0,
          expandedRowRender: (row) => <EventDetails event={row} />,
        }}
        columns={[
          { title: 'When', dataIndex: 'ts', width: 110, render: (ts: string) => <Tooltip title={dateTime(ts)}>{ago(ts)}</Tooltip> },
          { title: 'Severity', dataIndex: 'severity', width: 110, render: (s: string) => <SeverityTag severity={s} /> },
          {
            title: 'Change',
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
      <MappingJson hash={shown?.hash ?? null} title={shown ? `Mapping version ${shown.number}` : ''} onClose={() => setShown(null)} />
      <Compare pair={pair} onClose={() => setPair(null)} />
    </Flex>
  )
}
