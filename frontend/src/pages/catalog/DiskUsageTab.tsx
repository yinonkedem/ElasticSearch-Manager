import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Descriptions, Flex, Select, Skeleton, Spin, Table, Tooltip, Typography } from 'antd'
import { useState } from 'react'

import { api, type DiskUsageReport, type FamilyDetail, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { SERIES } from '../../theme/viz'
import { bytes, dateTime } from '../../utils/format'
import { msg, t } from '../../i18n'

interface Sizes {
  total: number
  inverted_index: number
  stored_fields: number
  doc_values: number
  points: number
  norms: number
  term_vectors: number
  knn_vectors: number
}

interface Result {
  store_bytes: number
  all_fields: Sizes
  fields: Record<string, Sizes>
}

interface Row extends Sizes {
  path: string
  share: number
}

const META_HELP: Record<string, string> = {
  _source: msg('The original documents, as sent'),
  _id: msg('Document IDs'),
  _seq_no: msg('Sequence numbers (replication bookkeeping)'),
  _primary_term: msg('Replication bookkeeping'),
  _version: msg('Document versions'),
  _recovery_source: msg('Kept briefly for replica recovery'),
  _ignored_source: msg('Values kept for synthetic _source'),
}

function Share({ value }: { value: number }) {
  return (
    <Flex gap={8} align="center">
      <div style={{ flex: 1, minWidth: 60, height: 6, borderRadius: 3, background: `${SERIES[0]}33` }}>
        <div style={{ width: `${Math.max(value, 0.5)}%`, height: '100%', borderRadius: 3, background: SERIES[0] }} />
      </div>
      <span style={{ width: 44, textAlign: 'end' }}>{value < 1 ? '<1' : Math.round(value)}%</span>
    </Flex>
  )
}

function ResultTable({ result }: { result: Result }) {
  const fieldsTotal = Object.values(result.fields).reduce((sum, s) => sum + s.total, 0) || 1
  const rows: Row[] = Object.entries(result.fields)
    .map(([path, s]) => ({ path, ...s, share: (100 * s.total) / fieldsTotal }))
    .sort((a, b) => b.total - a.total)
  return (
    <Table<Row>
      rowKey="path"
      size="small"
      dataSource={rows}
      pagination={{ pageSize: 25, hideOnSinglePage: true, showSizeChanger: false }}
      scroll={{ x: 900 }}
      columns={[
        {
          title: t('Field'),
          dataIndex: 'path',
          render: (p: string) =>
            META_HELP[p] ? (
              <Tooltip title={t(META_HELP[p] ?? '')}>
                <Typography.Text code>{p}</Typography.Text>
              </Tooltip>
            ) : (
              <Typography.Text code>{p}</Typography.Text>
            ),
        },
        { title: t('Size'), dataIndex: 'total', align: 'right', render: (v: number) => bytes(v), sorter: (a, b) => a.total - b.total },
        { title: t('Share of all fields'), dataIndex: 'share', width: 200, render: (v: number) => <Share value={v} /> },
        { title: t('Inverted index'), dataIndex: 'inverted_index', align: 'right', render: (v: number) => bytes(v) },
        { title: t('Doc values'), dataIndex: 'doc_values', align: 'right', render: (v: number) => bytes(v) },
        { title: t('Stored'), dataIndex: 'stored_fields', align: 'right', render: (v: number) => bytes(v) },
        { title: t('Points'), dataIndex: 'points', align: 'right', render: (v: number) => bytes(v) },
        {
          title: t('Other'),
          key: 'other',
          align: 'right',
          render: (_, r) => (
            <Tooltip title={t('Norms, term vectors and vectors')}>{bytes(r.norms + r.term_vectors + r.knn_vectors)}</Tooltip>
          ),
        },
      ]}
    />
  )
}

function ReportView({ report }: { report: DiskUsageReport }) {
  if (report.status === 'running') {
    return (
      <Alert
        type="info"
        showIcon
        icon={<Spin size="small" />}
        title={t('Analyzing {index_name}…', { index_name: report.index_name })}
        description={t('Started {when} by {user}. Large indices take minutes.', { when: dateTime(report.requested_at), user: report.requested_by ?? t('an admin') })}
      />
    )
  }
  if (report.status === 'failed') {
    return <Alert type="error" showIcon title={t('The analysis of {index_name} failed', { index_name: report.index_name })} description={report.error} />
  }
  const result = report.result as unknown as Result
  return (
    <Flex vertical gap={12}>
      <Descriptions
        size="small"
        bordered
        column={{ xs: 1, md: 3 }}
        items={[
          { key: 'index', label: t('Index'), children: report.index_name },
          { key: 'size', label: t('Primary store size'), children: bytes(result.store_bytes) },
          { key: 'when', label: t('Analyzed'), children: t('{finished_at} by {value}', { finished_at: dateTime(report.finished_at), value: report.requested_by ?? '–' }) },
        ]}
      />
      <ResultTable result={result} />
    </Flex>
  )
}

export function DiskUsageTab({ family }: { family: FamilyDetail }) {
  const { hasRole } = useAuth()
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const open = family.indices.filter((i) => i.status === 'open')
  const [index, setIndex] = useState<string | undefined>(open[0]?.name)
  const reports = useQuery({
    queryKey: ['disk-usage', family.id],
    queryFn: async (): Promise<DiskUsageReport[]> =>
      unwrap(await api.GET('/api/catalog/families/{family_id}/disk-usage', { params: { path: { family_id: family.id } } })),
    refetchInterval: (query) => (query.state.data?.some((r) => r.status === 'running') ? 3000 : false),
  })
  const start = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST('/api/catalog/families/{family_id}/disk-usage', {
          params: { path: { family_id: family.id } },
          body: { index },
        }),
      ),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ['disk-usage', family.id] }),
    onError: (error) => void message.error(error.message),
  })
  const capability = family.disk_usage as { ok?: boolean } | null | undefined
  const notAllowed = capability?.ok === false
  const running = reports.data?.some((r) => r.status === 'running')
  const latest = reports.data?.[0]

  return (
    <Flex vertical gap={16}>
      <Typography.Text type="secondary">{t('How much disk each field takes in one index, split by data structure (inverted index for search, doc values for aggregations and sorting, stored fields, points). Elasticsearch reads the whole index to measure it, so it runs only when an admin asks, one index at a time.')}</Typography.Text>
      {notAllowed && (
        <Alert
          type="info"
          showIcon
          title={t('Not enabled on this cluster')}
          description={t('The account ES Manager uses here may not run this analysis. To enable it, create the role in es-setup/esm_disk_usage-role.json and add it to the esm-monitor user. It allows only this analysis: it cannot read or change data.')}
        />
      )}
      {hasRole('admin') && !notAllowed && (
        <Flex gap={8} wrap align="center">
          <Select<string> style={{ minWidth: 280 }} value={index} onChange={setIndex}
            options={open.map((i) => ({ value: i.name, label: t('{name} ({pri_store_bytes} primary)', { name: i.name, pri_store_bytes: bytes(i.pri_store_bytes) }) }))} />
          <Button type="primary" onClick={() => start.mutate()} loading={start.isPending} disabled={!index || running}>{t('Analyze disk usage')}</Button>
        </Flex>
      )}
      {reports.isError && <Alert type="error" showIcon title={reports.error.message} />}
      {reports.isPending ? (
        <Skeleton active />
      ) : latest ? (
        <ReportView report={latest} />
      ) : (
        <Typography.Text type="secondary">{t('No analysis yet for this pattern.')}</Typography.Text>
      )}
    </Flex>
  )
}
