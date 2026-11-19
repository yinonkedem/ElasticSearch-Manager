import { CheckCircleFilled, ClockCircleOutlined, CloseCircleFilled, DeleteOutlined, SyncOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  App,
  Button,
  Card,
  Flex,
  Form,
  Input,
  Popconfirm,
  Select,
  Skeleton,
  Switch,
  Table,
  Tag,
  Tooltip,
  Typography,
} from 'antd'
import { useState } from 'react'
import { Link } from 'react-router'

import { type AuditSource, type ClusterAdmin, api, unwrap } from '../../api/client'
import { ago, count, dateTime } from '../../utils/format'
import { msg, t, tx } from '../../i18n'

const DEFAULT_PATTERN = 'logs-elasticsearch.audit-*'

interface TestResult {
  ok: boolean
  error?: string
  warnings: string[]
  profile?: string
  detected_profile?: string
  newest_at?: string
  events_last_day?: number
  clusters: { uuid: string | null; events: number; cluster_id: number | null; cluster: string | null }[]
  samples: { ts: string; who: string | null; event_action: string; action: string | null; cluster: string | null }[]
}

interface SourceValues {
  cluster_id: number
  pattern: string
  profile: 'auto' | 'raw' | 'ecs'
  history_days: number
}

const FORMAT: Record<string, string> = {
  raw: msg('audit log lines as Elasticsearch writes them'),
  ecs: msg('Filebeat module / Elastic Agent (ECS fields)'),
}

function StatusTag({ source }: { source: AuditSource }) {
  if (!source.enabled) return <Tag>{t('paused')}</Tag>
  if (source.status === 'ok')
    return (
      <Tag color="success" icon={<CheckCircleFilled />}>{t('up to date')}</Tag>
    )
  if (source.status === 'catching_up')
    return (
      <Tag color="processing" icon={<SyncOutlined />}>{t('catching up')}</Tag>
    )
  if (source.status === 'error')
    return (
      <Tooltip title={source.status_message}>
        <Tag color="error" icon={<CloseCircleFilled />}>{t('cannot read')}</Tag>
      </Tooltip>
    )
  return <Tag icon={<ClockCircleOutlined />}>{t('waiting for the first read')}</Tag>
}

function TestPanel({ result }: { result: TestResult }) {
  return (
    <Flex vertical gap={8}>
      {result.ok ? (
        <Alert
          type="success"
          showIcon
          title={
            result.profile
              ? t('The portal can read it: {count} audit events in the last day, {format}.', { count: count(result.events_last_day ?? 0), format: t(FORMAT[result.profile] ?? result.profile) })
              : t('The portal can read it: {count} audit events in the last day.', { count: count(result.events_last_day ?? 0) })
          }
        />
      ) : (
        <Alert type="error" showIcon title={result.error ?? t('The stream cannot be read.')} />
      )}
      {result.warnings.map((w) => (
        <Alert key={w} type="warning" showIcon title={w} />
      ))}
      {result.clusters.length > 0 && (
        <Table
          size="small"
          rowKey={(row) => row.uuid ?? '-'}
          pagination={false}
          dataSource={result.clusters}
          columns={[
            {
              title: t('Events of'),
              key: 'cluster',
              render: (_, row) =>
                row.cluster ?? (
                  <Typography.Text type="secondary">
                    {t('a cluster this portal does not know ({uuid})', { uuid: row.uuid ?? t('no uuid') })}
                  </Typography.Text>
                ),
            },
            { title: t('Events in the last day'), dataIndex: 'events', align: 'right', render: (v: number) => count(v) },
          ]}
        />
      )}
      {result.samples.length > 0 && (
        <Card size="small" title={t('Newest refusals, failures and changes')}>
          {result.samples.map((s) => (
            <div key={`${s.ts}-${s.action}-${s.event_action}`}>
              <Typography.Text type="secondary">{dateTime(s.ts)}</Typography.Text> {s.cluster ?? '?'}: {s.who ?? t('(author on another event)')}{' '}
              <Typography.Text code>{s.event_action}</Typography.Text> {s.action}
            </div>
          ))}
        </Card>
      )}
    </Flex>
  )
}

function ConnectForm({ clusters }: { clusters: ClusterAdmin[] }) {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [form] = Form.useForm<SourceValues>()
  const [result, setResult] = useState<TestResult | null>(null)
  const test = useMutation({
    mutationFn: async (values: SourceValues) =>
      unwrap(
        await api.POST('/api/admin/audit/sources/test', {
          body: { cluster_id: values.cluster_id, pattern: values.pattern, profile: values.profile },
        }),
      ) as unknown as TestResult,
    onSuccess: setResult,
  })
  const create = useMutation({
    mutationFn: async (values: SourceValues) => unwrap(await api.POST('/api/admin/audit/sources', { body: values })),
    onSuccess: () => {
      void message.success(t('Connected: the first events are read within a minute'))
      form.resetFields()
      setResult(null)
      void queryClient.invalidateQueries({ queryKey: ['audit-sources'] })
      void queryClient.invalidateQueries({ queryKey: ['audit-status'] })
    },
  })
  return (
    <Card size="small" title={t('Connect an audit stream')}>
      <Form
        form={form}
        layout="vertical"
        initialValues={{ pattern: DEFAULT_PATTERN, profile: 'auto', history_days: 1 }}
        onFinish={(values) => create.mutate(values)}
        style={{ maxWidth: 720 }}
      >
        <Form.Item
          label={t('The cluster that holds the audit data stream')}
          name="cluster_id"
          rules={[{ required: true, message: t('Choose the cluster') }]}
          extra={t("Read with that cluster's account, which needs the esm_audit_reader role. One stream may hold the events of several clusters: each event is matched to its cluster by cluster uuid.")}
        >
          <Select options={clusters.map((c) => ({ value: c.id, label: `${c.name} (${c.environment})` }))} />
        </Form.Item>
        <Form.Item label={t('Data stream or index pattern')} name="pattern" rules={[{ required: true }]}>
          <Input />
        </Form.Item>
        <Flex gap={16} wrap>
          <Form.Item label={t('Format')} name="profile" style={{ minWidth: 300 }}>
            <Select
              options={[
                { value: 'auto', label: t('Find out from the documents') },
                { value: 'raw', label: t('Audit log lines as Elasticsearch writes them') },
                { value: 'ecs', label: t('Filebeat module or Elastic Agent (ECS)') },
              ]}
            />
          </Form.Item>
          <Form.Item label={t('Read the history of')} name="history_days" style={{ minWidth: 200 }}>
            <Select
              options={[
                { value: 0, label: t('Only from now on') },
                { value: 1, label: t('The last day') },
                { value: 7, label: t('The last 7 days') },
                { value: 30, label: t('The last 30 days') },
              ]}
            />
          </Form.Item>
        </Flex>
        {result && <TestPanel result={result} />}
        {create.isError && <Alert type="error" showIcon title={create.error.message} style={{ marginTop: 8 }} />}
        <Flex gap={8} style={{ marginTop: 12 }}>
          <Button loading={test.isPending} onClick={() => void form.validateFields().then((v) => test.mutate(v))}>{t('Test')}</Button>
          <Button type="primary" htmlType="submit" loading={create.isPending}>{t('Connect')}</Button>
        </Flex>
      </Form>
    </Card>
  )
}

/** Admin: where each cluster's security audit logs are, and how reading them goes. */
export function AuditPage() {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const sources = useQuery({
    queryKey: ['audit-sources'],
    queryFn: async () => unwrap(await api.GET('/api/admin/audit/sources')),
    refetchInterval: 15_000,
  })
  const clusters = useQuery({
    queryKey: ['admin-clusters'],
    queryFn: async (): Promise<ClusterAdmin[]> => unwrap(await api.GET('/api/admin/clusters')),
  })
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['audit-sources'] })
    void queryClient.invalidateQueries({ queryKey: ['audit-status'] })
  }
  const update = useMutation({
    mutationFn: async ({ id, enabled }: { id: number; enabled: boolean }) =>
      unwrap(await api.PUT('/api/admin/audit/sources/{source_id}', { params: { path: { source_id: id } }, body: { enabled } })),
    onSuccess: refresh,
    onError: (err) => message.error(err.message),
  })
  const remove = useMutation({
    mutationFn: async (id: number) =>
      unwrap(await api.DELETE('/api/admin/audit/sources/{source_id}', { params: { path: { source_id: id } } })),
    onSuccess: refresh,
    onError: (err) => message.error(err.message),
  })

  if (sources.isPending) return <Skeleton active />
  const data = sources.data

  return (
    <>
      <Typography.Title level={2}>{t('Audit logs')}</Typography.Title>
      <Typography.Paragraph type="secondary" style={{ maxWidth: 860 }}>
        {tx("Who did what comes from each cluster's security audit log, shipped by Filebeat (or Elastic Agent) into a data stream in the same network. ES Manager reads it once a minute: it counts requests per user and API key, keeps security and admin changes, refused requests and failed sign-ins one by one (never request bodies), and finds who made each change in the timeline. The results go to the telemetry store. Setup: {guide}, section 7.", { guide: <Typography.Text code>deploy/es-setup/README.md</Typography.Text> })}
      </Typography.Paragraph>
      {sources.isError && <Alert type="error" showIcon title={sources.error.message} />}
      {data && !data.telemetry && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 16 }}
          title={t('Set up the telemetry store first: the counts and events are kept there.')}
          description={<Link to="/admin/telemetry">{t('Telemetry store')}</Link>}
        />
      )}
      {data && data.sources.length > 0 && (
        <Card size="small" title={t('Audit streams')} style={{ marginBottom: 16 }}>
          <Table<AuditSource>
            size="small"
            rowKey="id"
            pagination={false}
            dataSource={data.sources}
            scroll={{ x: 960 }}
            columns={[
              {
                title: t('Stream'),
                key: 'stream',
                render: (_, s) => (
                  <Flex vertical gap={2}>
                    <span>{s.cluster}</span>
                    <Typography.Text code style={{ fontSize: 12, whiteSpace: 'nowrap' }}>
                      {s.pattern}
                    </Typography.Text>
                  </Flex>
                ),
              },
              {
                title: t('Format'),
                key: 'format',
                render: (_, s) => {
                  const shape = s.profile === 'auto' ? s.detected_profile : s.profile
                  return shape ? t(FORMAT[shape] ?? shape) : <Typography.Text type="secondary">{t('not known yet')}</Typography.Text>
                },
              },
              { title: t('Status'), key: 'status', render: (_, s) => <StatusTag source={s} /> },
              {
                title: t('Clusters in it'),
                key: 'clusters',
                render: (_, s) => (
                  <Flex vertical gap={2}>
                    {s.clusters.map((c) => (
                      <span key={c.id}>
                        {c.name}{' '}
                        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                          {c.since ? t('from {date}', { date: dateTime(c.since) }) : ''}
                        </Typography.Text>
                      </span>
                    ))}
                    {Object.keys(s.unknown_clusters).length > 0 && (
                      <Tooltip title={Object.keys(s.unknown_clusters).join(', ')}>
                        <Typography.Text type="secondary" style={{ fontSize: 12 }}>{t('+ events of {length} cluster(s) this portal does not know', { length: Object.keys(s.unknown_clusters).length })}</Typography.Text>
                      </Tooltip>
                    )}
                  </Flex>
                ),
              },
              {
                title: t('Newest event'),
                key: 'newest',
                render: (_, s) => (
                  <Tooltip title={t('Read up to {read_until}', { read_until: dateTime(s.read_until) })}>{ago(s.last_event_at)}</Tooltip>
                ),
              },
              {
                title: t('Last read'),
                key: 'stats',
                render: (_, s) => {
                  const stats = s.stats as { events?: number; requests?: number; kept?: number }
                  return stats.events != null
                    ? t('{events} events, {requests} requests, {kept} kept', { events: count(stats.events), requests: count(stats.requests ?? 0), kept: count(stats.kept ?? 0) })
                    : '–'
                },
              },
              {
                title: t('Read'),
                key: 'enabled',
                render: (_, s) => (
                  <Switch
                    checked={s.enabled}
                    aria-label={t('Read {pattern} on {cluster}', { pattern: s.pattern, cluster: s.cluster })}
                    onChange={(enabled) => update.mutate({ id: s.id, enabled })}
                  />
                ),
              },
              {
                key: 'remove',
                render: (_, s) => (
                  <Popconfirm
                    title={t('Stop reading this stream?')}
                    description={t('What was read stays. Connecting it again continues where it stopped.')}
                    onConfirm={() => remove.mutate(s.id)}
                  >
                    <Button size="small" icon={<DeleteOutlined />} aria-label={t('Remove {pattern} on {cluster}', { pattern: s.pattern, cluster: s.cluster })} />
                  </Popconfirm>
                ),
              },
            ]}
          />
          {data.uncovered.length > 0 && (
            <Alert
              type="info"
              showIcon
              style={{ marginTop: 12 }}
              title={t('No audit events read yet for: {value}.', { value: data.uncovered.map((c) => c.name).join(', ') })}
              description={t('Ship their audit logs to a stream connected here (or connect the stream that has them).')}
            />
          )}
        </Card>
      )}
      {clusters.data && <ConnectForm clusters={clusters.data} />}
    </>
  )
}
