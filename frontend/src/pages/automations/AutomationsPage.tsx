import { CopyOutlined, DeleteOutlined, EditOutlined, PlayCircleOutlined, PlusOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Flex, Table, Tabs, Tag, Typography } from 'antd'
import { Link, useNavigate, useSearchParams } from 'react-router'

import { api, type AutomationRun, type AutomationSummary, unwrap } from '../../api/client'
import { t } from '../../i18n'
import { ago, dateTime } from '../../utils/format'
import { RunStatusTag, StepsTable } from './shared'

function Runs() {
  const runs = useQuery({
    queryKey: ['automation-runs'],
    queryFn: async (): Promise<AutomationRun[]> => unwrap(await api.GET('/api/automations/runs', { params: { query: { limit: 200 } } })),
  })
  if (runs.isError) return <Alert type="error" showIcon title={runs.error.message} />
  return (
    <Table<AutomationRun>
      rowKey="id"
      size="small"
      loading={runs.isPending}
      dataSource={runs.data}
      pagination={{ pageSize: 50, hideOnSinglePage: true }}
      scroll={{ x: 900 }}
      locale={{ emptyText: t('No automation has run yet.') }}
      expandable={{
        expandedRowRender: (run) => (
          <Flex vertical gap={8}>
            <Typography.Text>
              {Object.entries(run.values)
                .map(([key, value]) => `${key}: ${Array.isArray(value) ? value.join(', ') : String(value)}`)
                .join(' · ')}
            </Typography.Text>
            <StepsTable steps={run.steps} />
          </Flex>
        ),
      }}
      columns={[
        { title: t('When'), dataIndex: 'run_at', render: (v: string) => dateTime(v) },
        { title: t('Automation'), key: 'automation', render: (_, r) => <Link to={`/admin/automations/${r.automation}`}>{r.automation_name}</Link> },
        { title: t('Cluster'), dataIndex: 'cluster_name' },
        { title: t('Run by'), dataIndex: 'run_by', render: (v: string | null) => v ?? '–' },
        { title: t('Elasticsearch account'), dataIndex: 'account', render: (v: string | null) => v ?? '–' },
        { title: t('Result'), dataIndex: 'status', render: (status: string) => <RunStatusTag status={status} /> },
      ]}
    />
  )
}

/** Automations: Elasticsearch changes made from a few fields, with a dry run first. Admins only. */
export function AutomationsPage() {
  const navigate = useNavigate()
  const { modal, message } = App.useApp()
  const queryClient = useQueryClient()
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') === 'runs' ? 'runs' : 'list'
  const list = useQuery({
    queryKey: ['automations'],
    queryFn: async (): Promise<AutomationSummary[]> => unwrap(await api.GET('/api/automations')),
  })
  const copy = useMutation({
    mutationFn: async (slug: string) => unwrap(await api.POST('/api/automations/{slug}/copy', { params: { path: { slug } } })),
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: ['automations'] })
      navigate(`/admin/automations/${created.slug}/edit`)
    },
    onError: (error) => void message.error(error.message),
  })
  const remove = useMutation({
    mutationFn: async (slug: string) => unwrap(await api.DELETE('/api/automations/{slug}', { params: { path: { slug } } })),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ['automations'] }),
    onError: (error) => void message.error(error.message),
  })

  return (
    <Flex vertical gap={12}>
      <Flex justify="space-between" align="center" wrap gap={8}>
        <Typography.Title level={3} style={{ margin: 0 }}>
          {t('Automations')}
        </Typography.Title>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => navigate('/admin/automations/new')}>
          {t('New automation')}
        </Button>
      </Flex>
      <Typography.Text type="secondary">
        {t('Changes you make often, from a few fields: for example access for another AD group, like an existing role, for other index patterns. Each run checks the cluster first (dry run), then applies with an account you type.')}
      </Typography.Text>
      <Tabs
        activeKey={tab}
        onChange={(key) => setParams(key === 'runs' ? { tab: 'runs' } : {}, { replace: true })}
        items={[
          {
            key: 'list',
            label: t('Automations'),
            children: (
              <>
                {list.isError && <Alert type="error" showIcon title={list.error.message} />}
                <Table<AutomationSummary>
                  rowKey="slug"
                  loading={list.isPending}
                  dataSource={list.data}
                  pagination={false}
                  scroll={{ x: 900 }}
                  columns={[
                    {
                      title: t('Automation'),
                      key: 'name',
                      render: (_, a) => (
                        <Flex vertical gap={2}>
                          <Flex gap={8} align="center" wrap>
                            <Link to={`/admin/automations/${a.slug}`}>
                              <Typography.Text strong>{a.name}</Typography.Text>
                            </Link>
                            {a.builtin && <Tag>{t('built in')}</Tag>}
                          </Flex>
                          {a.description && (
                            <Typography.Paragraph type="secondary" ellipsis={{ rows: 2 }} style={{ margin: 0, fontSize: 12 }}>
                              {a.description}
                            </Typography.Paragraph>
                          )}
                        </Flex>
                      ),
                    },
                    { title: t('Steps'), dataIndex: 'steps', align: 'right', width: 80 },
                    {
                      title: t('Last run'),
                      key: 'last',
                      width: 200,
                      render: (_, a) => (a.last_run_at ? `${ago(a.last_run_at)}${a.last_run_by ? ` · ${a.last_run_by}` : ''}` : '–'),
                    },
                    {
                      title: '',
                      key: 'actions',
                      width: 260,
                      render: (_, a) => (
                        <Flex gap={4} wrap>
                          <Button size="small" type="primary" icon={<PlayCircleOutlined />} onClick={() => navigate(`/admin/automations/${a.slug}`)}>
                            {t('Run')}
                          </Button>
                          {a.builtin ? (
                            <Button size="small" icon={<CopyOutlined />} loading={copy.isPending && copy.variables === a.slug} onClick={() => copy.mutate(a.slug)}>
                              {t('Copy to change')}
                            </Button>
                          ) : (
                            <>
                              <Button size="small" icon={<EditOutlined />} aria-label={t('Edit')} onClick={() => navigate(`/admin/automations/${a.slug}/edit`)} />
                              <Button
                                size="small"
                                danger
                                icon={<DeleteOutlined />}
                                aria-label={t('Delete')}
                                onClick={() =>
                                  modal.confirm({
                                    title: t('Delete the automation {name}?', { name: a.name }),
                                    content: t('Its run history stays.'),
                                    okText: t('Delete'),
                                    okButtonProps: { danger: true },
                                    onOk: () => remove.mutate(a.slug),
                                  })
                                }
                              />
                            </>
                          )}
                        </Flex>
                      ),
                    },
                  ]}
                />
              </>
            ),
          },
          { key: 'runs', label: t('Run history'), children: <Runs /> },
        ]}
      />
    </Flex>
  )
}
