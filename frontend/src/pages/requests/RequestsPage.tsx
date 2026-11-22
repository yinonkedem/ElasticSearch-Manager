import { PlusOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Flex, Table, Tabs, Typography } from 'antd'
import { Link, useNavigate, useSearchParams } from 'react-router'

import { api, type RequestSummary, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { ago } from '../../utils/format'
import { KindTag, RequestStatusTag } from './RequestTags'
import { t } from '../../i18n'

const OPEN = new Set(['submitted', 'in_review'])

function RequestTable({ rows, loading, empty }: { rows: RequestSummary[] | undefined; loading: boolean; empty: string }) {
  return (
    <Table<RequestSummary>
      rowKey="id"
      loading={loading}
      dataSource={rows}
      pagination={{ pageSize: 50, hideOnSinglePage: true }}
      scroll={{ x: 900 }}
      locale={{ emptyText: empty }}
      columns={[
        {
          title: t('Request'),
          key: 'title',
          render: (_, r) => (
            <Flex vertical gap={2}>
              <Flex gap={6} align="center" wrap>
                <Link to={`/requests/${r.id}`}>
                  <Typography.Text strong>{r.title}</Typography.Text>
                </Link>
                <KindTag kind={r.kind} />
              </Flex>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {r.number}
              </Typography.Text>
            </Flex>
          ),
        },
        {
          title: t('Project'),
          key: 'project',
          render: (_, r) =>
            r.project_id ? (
              <Link to={`/projects/${r.project_id}`}>{r.project_slug}</Link>
            ) : (
              <Typography.Text code>{r.project_slug ?? '–'}</Typography.Text>
            ),
        },
        { title: t('Status'), dataIndex: 'status', render: (s: RequestSummary['status']) => <RequestStatusTag status={s} /> },
        { title: t('Asked by'), dataIndex: 'requested_by', render: (v: string | null) => v ?? '–' },
        { title: t('Datasets'), dataIndex: 'datasets', align: 'right' },
        { title: t('Cluster'), dataIndex: 'target_cluster', render: (v: string | null) => v ?? '–' },
        {
          title: t('Updated'),
          key: 'updated',
          render: (_, r) => ago(r.updated_at ?? r.created_at),
          sorter: (a, b) => (a.updated_at ?? a.created_at).localeCompare(b.updated_at ?? b.created_at),
        },
      ]}
    />
  )
}

/** Requests for Elasticsearch: teams see theirs, the DBA team reviews them all. */
export function RequestsPage() {
  const { hasRole } = useAuth()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const admin = hasRole('admin')
  const seesAll = hasRole('viewer')
  const requests = useQuery({
    queryKey: ['requests'],
    queryFn: async (): Promise<RequestSummary[]> => unwrap(await api.GET('/api/requests')),
  })
  const mine = useQuery({
    queryKey: ['requests', 'mine'],
    enabled: seesAll,
    queryFn: async (): Promise<RequestSummary[]> => unwrap(await api.GET('/api/requests', { params: { query: { mine: true } } })),
  })
  const canAsk = hasRole('developer')
  const tab = params.get('tab') ?? (admin ? 'review' : 'all')
  const rows = requests.data ?? []

  return (
    <Flex vertical gap={16}>
      <Flex justify="space-between" align="center" wrap gap={8}>
        <div>
          <Typography.Title level={3} style={{ margin: 0 }}>{t('Requests')}</Typography.Title>
          <Typography.Text type="secondary">{t('Ask for Elasticsearch here: the DBA team reviews each request and sets it up the recommended way.')}</Typography.Text>
        </div>
        {canAsk && (
          <Button type="primary" icon={<PlusOutlined />} onClick={() => void navigate('/requests/new')}>{t('New request')}</Button>
        )}
      </Flex>
      {requests.isError && <Alert type="error" showIcon title={requests.error.message} />}
      {seesAll ? (
        <Tabs
          activeKey={tab}
          onChange={(key) => setParams({ tab: key }, { replace: true })}
          items={[
            ...(admin
              ? [
                  {
                    key: 'review',
                    label: t('To review ({length})', { length: rows.filter((r) => OPEN.has(r.status)).length }),
                    children: (
                      <RequestTable
                        rows={rows.filter((r) => OPEN.has(r.status))}
                        loading={requests.isPending}
                        empty={t('Nothing waits for review.')}
                      />
                    ),
                  },
                ]
              : []),
            {
              key: 'all',
              label: t('All'),
              children: <RequestTable rows={rows} loading={requests.isPending} empty={t('No requests yet.')} />,
            },
            {
              key: 'mine',
              label: t('Mine'),
              children: <RequestTable rows={mine.data} loading={mine.isPending} empty={t('You have not asked for anything yet.')} />,
            },
          ]}
        />
      ) : (
        <RequestTable
          rows={rows}
          loading={requests.isPending}
          empty={t('No requests yet. Start one with New request: describe your data, and the DBA team sets it up.')}
        />
      )}
    </Flex>
  )
}
