import { DeleteOutlined, DownloadOutlined, PrinterOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Alert, Breadcrumb, Button, Card, Col, Empty, Flex, Popconfirm, Row, Skeleton, Table, Tag, Typography } from 'antd'
import { Link, useParams } from 'react-router'

import { api, type ProjectReport, type ReportCluster, type ReportObject, type ReportPattern, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { FindingList } from '../../components/Findings'
import { language, msg, t } from '../../i18n'
import { ago, bytes, count, date, dateTime, rate } from '../../utils/format'
import { KindTag as RequestKindTag, RequestStatusTag } from '../requests/RequestTags'

const OBJECT_KINDS: Record<string, string> = {
  index_template: msg('Index template'),
  component_template: msg('Component template'),
  legacy_template: msg('Legacy template'),
  ilm_policy: msg('Lifecycle policy'),
  ingest_pipeline: msg('Ingest pipeline'),
  role: msg('Role'),
  role_mapping: msg('Role mapping'),
  user: msg('User'),
  api_key: msg('API key'),
}

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <Card size="small">
      <Typography.Text type="secondary">{label}</Typography.Text>
      <div style={{ fontSize: 20, fontWeight: 600 }}>{value}</div>
    </Card>
  )
}

function csv(report: ProjectReport): string {
  const rows: (string | number | null | undefined)[][] = [
    ['cluster', 'what', 'name', 'documents', 'bytes', 'detail'],
  ]
  for (const c of report.clusters) {
    for (const p of c.patterns) {
      rows.push([c.name, 'index pattern', p.pattern, p.docs, p.size, p.lifecycle_policy ?? ''])
      for (const i of p.index_list) rows.push([c.name, 'index', i.name, i.docs, i.size, i.data_stream ?? ''])
    }
    for (const s of c.data_streams) rows.push([c.name, 'data stream', s.name, null, s.size, s.template ?? ''])
    for (const o of c.objects) rows.push([c.name, o.kind, o.name, null, null, `${o.why}${o.detail ? `; ${o.detail}` : ''}`])
  }
  const cell = (v: string | number | null | undefined) => {
    const text = v === null || v === undefined ? '' : String(v).replace(/[⁦-⁩‎‏]/g, '')
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
  }
  return rows.map((row) => row.map(cell).join(',')).join('\n') + '\n'
}

function download(filename: string, content: string, type: string) {
  const url = URL.createObjectURL(new Blob([content], { type }))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}

function Patterns({ patterns }: { patterns: ReportPattern[] }) {
  return (
    <Table<ReportPattern>
      rowKey="id"
      size="small"
      pagination={false}
      dataSource={patterns}
      scroll={{ x: 1000 }}
      locale={{ emptyText: t('No index pattern on this cluster.') }}
      expandable={{
        expandedRowRender: (p) => (
          <Table
            rowKey="name"
            size="small"
            pagination={{ pageSize: 20, hideOnSinglePage: true }}
            dataSource={p.index_list}
            columns={[
              { title: t('Index'), dataIndex: 'name', render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
              { title: t('Data stream'), dataIndex: 'data_stream', render: (v: string | null) => v ?? '–' },
              { title: t('Health'), dataIndex: 'health', render: (v: string | null) => v ?? '–' },
              { title: t('Documents'), dataIndex: 'docs', align: 'right', render: (v: number | null) => count(v) },
              { title: t('Size'), dataIndex: 'size', align: 'right', render: (v: number | null) => bytes(v) },
              { title: t('Created'), dataIndex: 'created_at', render: (v: string | null) => date(v) },
              {
                title: t('Lifecycle'),
                key: 'phase',
                render: (_, i) => (i.lifecycle_error ? <Tag color="error">{i.lifecycle_error.slice(0, 60)}</Tag> : (i.lifecycle_phase ?? '–')),
              },
            ]}
          />
        ),
      }}
      columns={[
        {
          title: t('Index pattern'),
          key: 'name',
          render: (_, p) => (
            <Link to={`/catalog/families/${p.id}`}>
              <Typography.Text code>{p.pattern}</Typography.Text>
            </Link>
          ),
        },
        { title: t('Kind'), dataIndex: 'kind' },
        { title: t('Index mode'), dataIndex: 'index_mode', render: (v: string | null) => v ?? '–' },
        { title: t('Indices'), dataIndex: 'indices', align: 'right' },
        { title: t('Documents'), dataIndex: 'docs', align: 'right', render: (v: number) => count(v) },
        { title: t('Size'), dataIndex: 'size', align: 'right', render: (v: number) => bytes(v) },
        { title: t('Oldest'), dataIndex: 'oldest', render: (v: string | null) => date(v) },
        { title: t('Newest'), dataIndex: 'newest', render: (v: string | null) => date(v) },
        {
          title: t('Lifecycle'),
          key: 'lifecycle',
          render: (_, p) => (
            <span>
              {p.lifecycle_policy ?? '–'}
              {p.lifecycle_errors > 0 && <Tag color="error" style={{ marginInlineStart: 6 }}>{t('{count} in error', { count: p.lifecycle_errors })}</Tag>}
            </span>
          ),
        },
        { title: t('Writing / searching'), key: 'rates', render: (_, p) => `${rate(p.indexing_rate)} / ${rate(p.search_rate)}` },
      ]}
    />
  )
}

function ClusterCard({ cluster }: { cluster: ReportCluster }) {
  return (
    <Card
      size="small"
      title={`${cluster.name}${cluster.environment && cluster.environment !== cluster.name ? ` · ${cluster.environment}` : ''}`}
      extra={
        <Typography.Text type="secondary">
          {t('{docs} documents · {size} in {indices} indices', { docs: count(cluster.docs), size: bytes(cluster.size), indices: count(cluster.indices) })}
        </Typography.Text>
      }
    >
      <Flex vertical gap={16}>
        <div>
          <Typography.Title level={5}>{t('Index patterns')}</Typography.Title>
          <Patterns patterns={cluster.patterns} />
        </div>
        {cluster.data_streams.length > 0 && (
          <div>
            <Typography.Title level={5}>{t('Data streams')}</Typography.Title>
            <Table
              rowKey="name"
              size="small"
              pagination={false}
              dataSource={cluster.data_streams}
              scroll={{ x: 800 }}
              columns={[
                { title: t('Name'), dataIndex: 'name', render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
                { title: t('Template'), dataIndex: 'template', render: (v: string | null) => v ?? '–' },
                { title: t('Lifecycle'), dataIndex: 'lifecycle_policy', render: (v: string | null) => v ?? '–' },
                { title: t('Backing indices'), dataIndex: 'backing_indices', align: 'right' },
                { title: t('Size'), dataIndex: 'size', align: 'right', render: (v: number | null) => bytes(v) },
                { title: t('Newest document'), dataIndex: 'newest_document', render: (v: string | null) => (v ? ago(v) : '–') },
              ]}
            />
          </div>
        )}
        <div>
          <Typography.Title level={5}>{t('What makes it, and who reaches it')}</Typography.Title>
          <Table<ReportObject>
            rowKey={(o) => `${o.kind}:${o.name}`}
            size="small"
            pagination={false}
            dataSource={cluster.objects}
            scroll={{ x: 800 }}
            locale={{ emptyText: t('Nothing found.') }}
            columns={[
              { title: t('Kind'), dataIndex: 'kind', render: (v: string) => t(OBJECT_KINDS[v] ?? v) },
              { title: t('Name'), dataIndex: 'name', render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
              { title: t('Why it is listed'), dataIndex: 'why' },
              { title: '', key: 'managed', render: (_, o) => (o.managed ? <Tag color="blue">{t('made by ES Manager')}</Tag> : null) },
              { title: t('Details'), dataIndex: 'detail', render: (v: string | null) => v ?? '' },
            ]}
          />
        </div>
      </Flex>
    </Card>
  )
}

/** Everything a project has on Elasticsearch, end to end: for its people, the DBA team, and before deleting. */
export function ProjectReportPage() {
  const { projectId } = useParams()
  const id = Number(projectId)
  const { hasRole } = useAuth()
  const report = useQuery({
    queryKey: ['project-report', id],
    enabled: Number.isInteger(id),
    queryFn: async (): Promise<ProjectReport> =>
      unwrap(await api.GET('/api/projects/{project_id}/report', { params: { path: { project_id: id } } })),
  })
  const findings = useQuery({
    queryKey: ['project-findings', id],
    enabled: Number.isInteger(id),
    queryFn: async () => unwrap(await api.GET('/api/advisor/projects/{project_id}', { params: { path: { project_id: id } } })),
  })
  if (report.isPending) return <Skeleton active />
  if (report.isError) return <Alert type="error" showIcon title={report.error.message} />
  const r = report.data
  const patterns = r.clusters.reduce((n, c) => n + c.patterns.length, 0)

  return (
    <Flex vertical gap={16}>
      <Breadcrumb
        className="esm-no-print"
        items={[
          { title: hasRole('viewer') ? <Link to="/projects">{t('Projects')}</Link> : <Link to="/">{t('My projects')}</Link> },
          { title: <Link to={`/projects/${r.id}`}>{r.name}</Link> },
          { title: t('Report') },
        ]}
      />
      <Flex justify="space-between" align="start" wrap gap={12}>
        <Flex vertical gap={4}>
          <Flex gap={8} align="center" wrap>
            <Typography.Title level={3} style={{ margin: 0 }}>
              {t('Report: {name}', { name: r.name })}
            </Typography.Title>
            {r.retired_at && <Tag>{t('retired')}</Tag>}
          </Flex>
          <Typography.Text type="secondary">
            {t('Everything the project has on Elasticsearch, as ES Manager collected it ({when}).', { when: dateTime(r.generated_at) })}
          </Typography.Text>
        </Flex>
        <Flex gap={8} wrap className="esm-no-print">
          <Button icon={<PrinterOutlined />} onClick={() => window.print()}>
            {t('Print')}
          </Button>
          <Button icon={<DownloadOutlined />} onClick={() => download(`report-${r.slug}.csv`, csv(r), 'text/csv')}>
            CSV
          </Button>
          {r.can_delete_script && (
            <Popconfirm
              title={t('A script that deletes all of it')}
              description={t('For you to read and run in Kibana Dev Tools. ES Manager never runs it.')}
              okText={t('Download')}
              onConfirm={() => window.open(`/api/projects/${r.id}/report/delete-script?lang=${language()}`, '_self')}
            >
              <Button danger icon={<DeleteOutlined />}>
                {t('Delete script…')}
              </Button>
            </Popconfirm>
          )}
        </Flex>
      </Flex>
      {r.retired_at && (
        <Alert
          type="info"
          showIcon
          title={t('Retired on {date} by {user}: its access is off. Its data stays until the DBA team deletes it.', { date: dateTime(r.retired_at), user: r.retired_by ?? '–' })}
        />
      )}
      <Row gutter={[12, 12]}>
        <Col xs={12} lg={3}><Tile label={t('Index patterns')} value={count(patterns)} /></Col>
        <Col xs={12} lg={3}><Tile label={t('Indices')} value={count(r.indices)} /></Col>
        <Col xs={12} lg={3}><Tile label={t('Documents')} value={count(r.docs)} /></Col>
        <Col xs={12} lg={3}><Tile label={t('Size on disk')} value={bytes(r.size)} /></Col>
        <Col xs={12} lg={3}><Tile label={t('Indexing')} value={rate(r.indexing_rate)} /></Col>
        <Col xs={12} lg={3}><Tile label={t('Search')} value={rate(r.search_rate)} /></Col>
        <Col xs={12} lg={3}><Tile label={t('Newest document')} value={r.newest_document ? ago(r.newest_document) : '–'} /></Col>
        <Col xs={12} lg={3}><Tile label={t('Members')} value={count(r.members)} /></Col>
      </Row>
      {r.clusters.length === 0 ? (
        <Empty description={t('The project has nothing on the clusters of this portal.')} />
      ) : (
        r.clusters.map((cluster) => <ClusterCard key={cluster.id} cluster={cluster} />)
      )}
      <Card size="small" title={t('Requests')}>
        <Table
          rowKey="id"
          size="small"
          pagination={false}
          dataSource={r.requests}
          locale={{ emptyText: t('No requests yet.') }}
          columns={[
            {
              title: t('Request'),
              key: 'number',
              render: (_, q) => (
                <Flex gap={6} align="center" wrap>
                  <Link to={`/requests/${q.id}`}>{q.number}</Link>
                  <RequestKindTag kind={q.kind as 'new' | 'change' | 'retire'} />
                </Flex>
              ),
            },
            { title: t('Title'), dataIndex: 'title' },
            { title: t('Status'), key: 'status', render: (_, q) => <RequestStatusTag status={q.status as never} /> },
            { title: t('Created'), dataIndex: 'created_at', render: (v: string) => date(v) },
            { title: t('Decided'), dataIndex: 'decided_at', render: (v: string | null) => date(v) },
          ]}
        />
      </Card>
      {findings.data && findings.data.length > 0 && (
        <Card size="small" title={t("Advisor: {length} finding(s) about this project's data", { length: findings.data.length })}>
          <FindingList findings={findings.data} />
        </Card>
      )}
    </Flex>
  )
}
