import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Descriptions, Flex, Select, Skeleton, Spin, Table, Tooltip, Typography } from 'antd'
import { useState } from 'react'

import { api, type DiskUsageReport, type FamilyDetail, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { SERIES } from '../../theme/viz'
import { bytes, dateTime } from '../../utils/format'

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
  _source: 'The original documents, as sent',
  _id: 'Document IDs',
  _seq_no: 'Sequence numbers (replication bookkeeping)',
  _primary_term: 'Replication bookkeeping',
  _version: 'Document versions',
  _recovery_source: 'Kept briefly for replica recovery',
  _ignored_source: 'Values kept for synthetic _source',
}

function Share({ value }: { value: number }) {
  return (
    <Flex gap={8} align="center">
      <div style={{ flex: 1, minWidth: 60, height: 6, borderRadius: 3, background: `${SERIES[0]}33` }}>
        <div style={{ width: `${Math.max(value, 0.5)}%`, height: '100%', borderRadius: 3, background: SERIES[0] }} />
      </div>
      <span style={{ width: 44, textAlign: 'right' }}>{value < 1 ? '<1' : Math.round(value)}%</span>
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
          title: 'Field',
          dataIndex: 'path',
          render: (p: string) =>
            META_HELP[p] ? (
              <Tooltip title={META_HELP[p]}>
                <Typography.Text code>{p}</Typography.Text>
              </Tooltip>
            ) : (
              <Typography.Text code>{p}</Typography.Text>
            ),
        },
        { title: 'Size', dataIndex: 'total', align: 'right', render: (v: number) => bytes(v), sorter: (a, b) => a.total - b.total },
        { title: 'Share of all fields', dataIndex: 'share', width: 200, render: (v: number) => <Share value={v} /> },
        { title: 'Inverted index', dataIndex: 'inverted_index', align: 'right', render: (v: number) => bytes(v) },
        { title: 'Doc values', dataIndex: 'doc_values', align: 'right', render: (v: number) => bytes(v) },
        { title: 'Stored', dataIndex: 'stored_fields', align: 'right', render: (v: number) => bytes(v) },
        { title: 'Points', dataIndex: 'points', align: 'right', render: (v: number) => bytes(v) },
        {
          title: 'Other',
          key: 'other',
          align: 'right',
          render: (_, r) => (
            <Tooltip title="Norms, term vectors and vectors">{bytes(r.norms + r.term_vectors + r.knn_vectors)}</Tooltip>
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
        title={`Analyzing ${report.index_name}…`}
        description={`Started ${dateTime(report.requested_at)} by ${report.requested_by ?? 'an admin'}. Large indices take minutes.`}
      />
    )
  }
  if (report.status === 'failed') {
    return <Alert type="error" showIcon title={`The analysis of ${report.index_name} failed`} description={report.error} />
  }
  const result = report.result as unknown as Result
  return (
    <Flex vertical gap={12}>
      <Descriptions
        size="small"
        bordered
        column={{ xs: 1, md: 3 }}
        items={[
          { key: 'index', label: 'Index', children: report.index_name },
          { key: 'size', label: 'Primary store size', children: bytes(result.store_bytes) },
          { key: 'when', label: 'Analyzed', children: `${dateTime(report.finished_at)} by ${report.requested_by ?? '–'}` },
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
      <Typography.Text type="secondary">
        How much disk each field takes in one index, split by data structure (inverted index for search, doc values for
        aggregations and sorting, stored fields, points). Elasticsearch reads the whole index to measure it, so it runs
        only when an admin asks, one index at a time.
      </Typography.Text>
      {notAllowed && (
        <Alert
          type="info"
          showIcon
          title="Not enabled on this cluster"
          description="The account ES Manager uses here may not run this analysis. To enable it, create the role in es-setup/esm_disk_usage-role.json and add it to the esm-monitor user. It allows only this analysis: it cannot read or change data."
        />
      )}
      {hasRole('admin') && !notAllowed && (
        <Flex gap={8} wrap align="center">
          <Select<string> style={{ minWidth: 280 }} value={index} onChange={setIndex}
            options={open.map((i) => ({ value: i.name, label: `${i.name} (${bytes(i.pri_store_bytes)} primary)` }))} />
          <Button type="primary" onClick={() => start.mutate()} loading={start.isPending} disabled={!index || running}>
            Analyze disk usage
          </Button>
        </Flex>
      )}
      {reports.isError && <Alert type="error" showIcon title={reports.error.message} />}
      {reports.isPending ? (
        <Skeleton active />
      ) : latest ? (
        <ReportView report={latest} />
      ) : (
        <Typography.Text type="secondary">No analysis yet for this pattern.</Typography.Text>
      )}
    </Flex>
  )
}
