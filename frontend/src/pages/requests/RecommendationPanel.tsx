import { CheckOutlined } from '@ant-design/icons'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  App,
  Button,
  Card,
  Collapse,
  Descriptions,
  Flex,
  Input,
  InputNumber,
  Modal,
  Select,
  Skeleton,
  Table,
  Tag,
  Typography,
} from 'antd'
import { useState } from 'react'

import {
  api,
  type ClusterFit,
  type DatasetOverrides,
  type DatasetSetup,
  type OnboardingRequest,
  type Overrides,
  type Recommendation,
  unwrap,
} from '../../api/client'
import { ModeTag } from '../../components/CatalogTags'
import { FitTag } from './RequestTags'
import { ltr, t } from '../../i18n'

const APPROVABLE = new Set(['submitted', 'in_review', 'approved', 'provisioning'])

function Json({ value }: { value: unknown }) {
  return (
    <pre style={{ margin: 0, maxHeight: 360, overflow: 'auto', fontSize: 12 }}>{JSON.stringify(value, null, 2)}</pre>
  )
}

function SetupCard({
  setup,
  editable,
  over,
  onChange,
}: {
  setup: DatasetSetup
  editable: boolean
  over: DatasetOverrides
  onChange: (value: DatasetOverrides) => void
}) {
  const s = setup.sizing
  const deleteAfter = (setup.lifecycle as { phases?: { delete?: { min_age?: string } } } | null)?.phases?.delete?.min_age
  const retention = deleteAfter ? deleteAfter.replace(/d$/, '') : undefined
  const primaries = s.primaries === 1 ? t('1 primary shard') : t('{count} primary shards', { count: s.primaries })
  const replicas = !s.replicas ? t('no replica') : s.replicas === 1 ? t('1 replica each') : t('{count} replicas each', { count: s.replicas })
  const set = (key: keyof DatasetOverrides, value: unknown) =>
    onChange({ ...over, [key]: value === null || value === undefined || value === '' ? null : value })
  return (
    <Card
      size="small"
      title={
        <Flex gap={8} align="center" wrap>
          <span>{setup.dataset}</span>
          <Typography.Text code>{setup.name}</Typography.Text>
          <Tag>{setup.kind === 'data_stream' ? t('data stream') : t('index behind an alias')}</Tag>
          <ModeTag mode={setup.index_mode} />
        </Flex>
      }
    >
      <Descriptions
        size="small"
        column={{ xs: 1, sm: 2, lg: 3 }}
        items={[
          {
            label: t('Shards'),
            children: t('{primaries}, {replicas} ({shards} kept at a time)', { primaries, replicas, shards: s.shards }),
          },
          { label: t('Disk to plan'), children: t('{disk_gb} GB ({total_gb} GB stored with copies)', { disk_gb: s.disk_gb, total_gb: s.total_gb }) },
          {
            label: t('Per day'),
            children: s.raw_gb_per_day !== null ? t('{sent} GB sent → {stored} GB stored', { sent: s.raw_gb_per_day, stored: s.primary_gb_per_day }) : '–',
          },
          {
            label: t('Rollover'),
            children: s.rollover_max_age ? t('at {size} per shard or after {age}', { size: s.rollover_max_primary_size, age: s.rollover_max_age }) : t('none'),
          },
          { label: t('Unknown fields'), children: setup.dynamic === 'strict' ? t('rejected') : setup.dynamic === 'true' ? t('added') : t('kept, not indexed') },
          { label: t('Template'), children: <Typography.Text code>{setup.template}</Typography.Text> },
        ]}
      />
      <ul style={{ margin: '8px 0', paddingInlineStart: 18 }}>
        {[...setup.notes, ...s.notes].map((note) => (
          <li key={note}>
            <Typography.Text type="secondary">{note}</Typography.Text>
          </li>
        ))}
      </ul>
      {editable && (
        <Flex gap={12} wrap align="end" style={{ marginBottom: 8 }}>
          <label>
            <div>{t('Index mode')}</div>
            <Select
              allowClear
              placeholder={t('recommended')}
              value={over.index_mode ?? undefined}
              onChange={(v) => set('index_mode', v)}
              style={{ width: 150 }}
              options={['standard', 'logsdb', 'time_series'].map((v) => ({ value: v, label: v }))}
            />
          </label>
          <label>
            <div>{t('Primary shards')}</div>
            <InputNumber min={1} max={128} placeholder={String(s.primaries)} value={over.primaries ?? null} onChange={(v) => set('primaries', v)} />
          </label>
          <label>
            <div>{t('Replicas')}</div>
            <InputNumber min={0} max={5} placeholder={String(s.replicas)} value={over.replicas ?? null} onChange={(v) => set('replicas', v)} />
          </label>
          {setup.kind === 'data_stream' && (
            <>
              <label>
                <div>{t('Keep (days)')}</div>
                <InputNumber min={1} max={3650} placeholder={retention} value={over.retention_days ?? null} onChange={(v) => set('retention_days', v)} />
              </label>
              <label>
                <div>{t('Hot (days)')}</div>
                <InputNumber min={1} max={3650} value={over.hot_days ?? null} onChange={(v) => set('hot_days', v)} />
              </label>
            </>
          )}
          <label>
            <div>{t('Unknown fields')}</div>
            <Select
              allowClear
              placeholder={t('recommended')}
              value={over.dynamic ?? undefined}
              onChange={(v) => set('dynamic', v)}
              style={{ width: 170 }}
              options={[
                { value: 'strict', label: t('reject (strict)') },
                { value: 'true', label: t('add (true)') },
                { value: 'false', label: t('keep only (false)') },
              ]}
            />
          </label>
        </Flex>
      )}
      <Collapse
        size="small"
        items={[
          { key: 'mapping', label: t('Mapping'), children: <Json value={setup.mapping} /> },
          { key: 'settings', label: t('Settings'), children: <Json value={setup.settings} /> },
          ...(setup.lifecycle ? [{ key: 'lifecycle', label: t('Lifecycle policy'), children: <Json value={setup.lifecycle} /> }] : []),
          ...(setup.pipeline ? [{ key: 'pipeline', label: t('Ingest pipeline'), children: <Json value={setup.pipeline} /> }] : []),
        ]}
      />
    </Card>
  )
}

/** The recommended setup. The DBA team picks the cluster, adjusts it and approves; teams see what they will get. */
export function RecommendationPanel({ request, admin }: { request: OnboardingRequest; admin: boolean }) {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const editable = admin && APPROVABLE.has(request.status)
  const [clusterId, setClusterId] = useState<number | null>(request.target_cluster_id)
  const [overrides, setOverrides] = useState<Overrides>(request.overrides)
  const [approving, setApproving] = useState(false)
  const [comment, setComment] = useState('')

  const rec = useQuery({
    queryKey: ['recommendation', request.id, clusterId, editable ? overrides : null],
    placeholderData: keepPreviousData,
    queryFn: async (): Promise<Recommendation> =>
      unwrap(
        await api.POST('/api/requests/{request_id}/recommendation', {
          params: { path: { request_id: request.id } },
          body: editable ? { cluster_id: clusterId, overrides } : {},
        }),
      ),
  })
  const target = clusterId ?? rec.data?.cluster_id ?? null

  const approve = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST('/api/requests/{request_id}/approve', {
          params: { path: { request_id: request.id } },
          body: { target_cluster_id: target ?? 0, overrides, comment: comment || null },
        }),
      ),
    onSuccess: (saved) => {
      void message.success(t('{number} approved: the setup plan is ready', { number: saved.number }))
      queryClient.setQueryData(['request', saved.id], saved)
      void queryClient.invalidateQueries({ queryKey: ['requests'] })
      void queryClient.invalidateQueries({ queryKey: ['request-counts'] })
      setApproving(false)
    },
  })

  if (rec.isPending) return <Skeleton active />
  if (rec.isError) return <Alert type="error" showIcon title={rec.error.message} />
  const data = rec.data

  return (
    <Flex vertical gap={12}>
      {editable && (
        <Card size="small" title={t('Where to set it up')}>
          <Table<ClusterFit>
            rowKey="cluster_id"
            size="small"
            pagination={false}
            dataSource={data.fits}
            scroll={{ x: 640 }}
            rowSelection={{
              type: 'radio',
              selectedRowKeys: target ? [target] : [],
              onChange: (keys) => setClusterId(Number(keys[0])),
            }}
            locale={{ emptyText: t('The portal has collected no cluster yet.') }}
            columns={[
              { title: t('Cluster'), dataIndex: 'cluster' },
              { title: t('Fit'), key: 'fit', render: (_, f) => <FitTag level={f.level} reasons={f.reasons} /> },
              { title: t('Disk needed'), dataIndex: 'disk_needed_gb', align: 'right', render: (v: number) => ltr(`${v} GB`) },
              { title: t('Free below 85%'), dataIndex: 'free_disk_gb', align: 'right', render: (v: number) => ltr(`${v} GB`) },
              { title: t('Shards'), key: 'shards', align: 'right', render: (_, f) => t('{needed} of {free} free', { needed: f.shards_needed, free: f.shard_headroom }) },
            ]}
          />
          <Flex gap={12} wrap align="end" style={{ marginTop: 12 }}>
            <label>
              <div>{t('API keys valid (days)')}</div>
              <InputNumber
                min={1}
                max={3650}
                value={overrides.key_expiration_days}
                onChange={(v) => setOverrides({ ...overrides, key_expiration_days: v ?? 365 })}
              />
            </label>
            <label>
              <div>{t('Template priority')}</div>
              <InputNumber
                min={101}
                max={10000}
                value={overrides.template_priority}
                onChange={(v) => setOverrides({ ...overrides, template_priority: v ?? 500 })}
              />
            </label>
            <Button type="primary" icon={<CheckOutlined />} disabled={!target} onClick={() => setApproving(true)}>
              {request.status === 'approved' || request.status === 'provisioning' ? t('Approve again with these choices') : t('Approve')}
            </Button>
          </Flex>
        </Card>
      )}
      <Typography.Text type="secondary">
        {data.license
          ? t('On {cluster} (Elasticsearch {version}, {license} license): about {disk} GB of disk and {shards} shards.', { cluster: data.cluster, version: data.version, license: data.license, disk: data.disk_gb, shards: data.shards })
          : t('On {cluster} (Elasticsearch {version}): about {disk} GB of disk and {shards} shards.', { cluster: data.cluster, version: data.version, disk: data.disk_gb, shards: data.shards })}
        {!data.synthetic_source && ` ${t('Disk estimates assume a stored _source (synthetic _source needs an Enterprise license).')}`}
      </Typography.Text>
      {data.setups.map((setup) => (
        <SetupCard
          key={setup.dataset}
          setup={setup}
          editable={editable}
          over={overrides.datasets?.[setup.dataset] ?? {}}
          onChange={(value) => setOverrides({ ...overrides, datasets: { ...overrides.datasets, [setup.dataset]: value } })}
        />
      ))}
      <Modal
        open={approving}
        title={t('Approve {number} on {value}?', { number: request.number, value: data.fits.find((f) => f.cluster_id === target)?.cluster ?? data.cluster })}
        okText={t('Approve')}
        confirmLoading={approve.isPending}
        onOk={() => approve.mutate()}
        onCancel={() => setApproving(false)}
      >
        <Typography.Paragraph>{t('ES Manager creates the project (if new) and a setup plan. Nothing changes on the cluster until you apply the plan or run its script.')}</Typography.Paragraph>
        {approve.isError && <Alert type="error" showIcon title={approve.error.message} style={{ marginBottom: 12 }} />}
        <Input.TextArea rows={3} placeholder={t('A note for the team (optional)')} value={comment} onChange={(e) => setComment(e.target.value)} />
      </Modal>
    </Flex>
  )
}
