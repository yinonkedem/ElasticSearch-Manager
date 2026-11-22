import { CheckCircleOutlined, StopOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Breadcrumb, Button, Card, Descriptions, Flex, Form, Input, Modal, Select, Table, Tag, Typography } from 'antd'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router'

import { api, type OnboardingRequest, type RequestChange, unwrap } from '../../api/client'
import { msg, t } from '../../i18n'

/** The answers a change can touch, named as the request's steps name them. */
const KEYS: Record<string, string> = {
  name: msg('Project name'),
  team: msg('Team / unit'),
  description: msg('What it holds'),
  criticality: msg('How critical'),
  classification: msg('Data classification'),
  personal_data: msg('Holds personal data'),
  directory_groups: msg("The team's AD groups"),
  contacts: msg('Contacts'),
  dataset: msg('Dataset'),
  field: msg('Field'),
  use_case: msg('What kind of data'),
  timestamp_field: msg('Time field'),
  updates: msg('Documents are changed or deleted by id later'),
  schema_stability: msg('New fields over time'),
  ingest: msg('Written by'),
  docs_per_day: msg('Documents per day'),
  gb_per_day: msg('or GB per day'),
  peak_docs_per_second: msg('Busiest second (documents)'),
  total_docs: msg('Documents in total'),
  total_gb: msg('or GB in total'),
  retention_days: msg('Keep for (days)'),
  hot_days: msg('Searched often for (days)'),
  growth_pct: msg('Growth in a year (%)'),
  searches_per_minute: msg('Searches per minute'),
  query_types: msg('Kinds of searches'),
  latency: msg('Answers needed'),
  writer_key: msg('An API key for the application that writes'),
  reader_key: msg('An API key for an application that reads'),
  kibana: msg('People of the team read the data themselves (Kibana), with their AD accounts'),
  reader_groups: msg('Other AD groups that read the data'),
  new_keys: msg('New API keys'),
}

const CHANGES: Record<string, { color: string; label: string }> = {
  added: { color: 'green', label: msg('added') },
  removed: { color: 'red', label: msg('removed') },
  changed: { color: 'gold', label: msg('changed') },
}

function shown(value: unknown): string {
  if (value === null || value === undefined || value === '') return '–'
  if (typeof value === 'boolean') return value ? t('yes') : t('no')
  if (Array.isArray(value)) return value.length ? value.map((v) => shown(v)).join(', ') : '–'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

/** What a change request changes, compared with what is set up now. */
export function ChangesCard({ request }: { request: OnboardingRequest }) {
  const changes = request.changes ?? []
  return (
    <Card size="small" title={t('What changes')} style={{ marginBottom: 12 }}>
      {request.base_number && (
        <Typography.Paragraph type="secondary">
          {t('Compared with what {number} set up.', { number: request.base_number })}
        </Typography.Paragraph>
      )}
      <Table<RequestChange>
        rowKey={(c) => `${c.scope}-${c.dataset ?? ''}-${c.key}-${String(c.before)}-${String(c.after)}`}
        size="small"
        pagination={false}
        dataSource={changes}
        locale={{ emptyText: t('Nothing changes yet: edit the request.') }}
        scroll={{ x: 700 }}
        columns={[
          {
            title: t('Where'),
            key: 'where',
            render: (_, c) => (c.scope === 'dataset' ? t('Dataset {value}', { value: c.dataset }) : c.scope === 'access' ? t('Access') : t('Project')),
          },
          {
            title: t('What'),
            key: 'what',
            render: (_, c) =>
              c.scope === 'project' && c.key === 'description' ? t('What the project does with Elasticsearch') : t(KEYS[c.key] ?? c.key),
          },
          {
            title: '',
            key: 'change',
            render: (_, c) => <Tag color={CHANGES[c.change]?.color}>{t(CHANGES[c.change]?.label ?? c.change)}</Tag>,
          },
          { title: t('Before'), key: 'before', render: (_, c) => <span dir="auto">{shown(c.before)}</span> },
          { title: t('After'), key: 'after', render: (_, c) => <span dir="auto">{shown(c.after)}</span> },
        ]}
      />
    </Card>
  )
}

/** Why the team retires the project, and what they want for its data. */
export function RetireCard({ request }: { request: OnboardingRequest }) {
  const retire = request.form.retire
  return (
    <Card size="small" title={t('Retire the project')} style={{ marginBottom: 12 }}>
      <Descriptions
        size="small"
        column={1}
        items={[
          { key: 'reason', label: t('Why the project stops'), children: <span dir="auto">{retire?.reason || '–'}</span> },
          { key: 'data', label: t('What the team wants for the data'), children: <span dir="auto">{retire?.data || '–'}</span> },
        ]}
      />
      <Alert
        type="info"
        showIcon
        style={{ marginTop: 12 }}
        title={t('The data stays.')}
        description={t("When the DBA team sets this up, the project's API keys stop working and its roles and role mappings are removed. Its data, templates and policies stay: only the DBA team deletes data, and the project's report lists all of it.")}
      />
    </Card>
  )
}

/** The DBA team's review of a retire request: on which cluster the project's access ends. */
export function RetireReview({ request, admin }: { request: OnboardingRequest; admin: boolean }) {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  // Where the portal last saw the project's access: the request's cluster when it is one of them.
  const accessOn = request.access_on ?? []
  const [clusterId, setClusterId] = useState<number | null>(
    accessOn.some((c) => c.id === request.target_cluster_id)
      ? (request.target_cluster_id ?? null)
      : (accessOn[0]?.id ?? request.target_cluster_id ?? null),
  )
  const others = accessOn.filter((c) => c.id !== (request.plan?.cluster_id ?? clusterId))
  const [confirming, setConfirming] = useState(false)
  const [comment, setComment] = useState('')
  const fleet = useQuery({ queryKey: ['fleet'], enabled: admin, queryFn: async () => unwrap(await api.GET('/api/fleet')) })
  const clusters = (fleet.data ?? []).flatMap((env) =>
    env.clusters.filter((c) => c.enabled).map((c) => ({ value: c.id, label: c.name === env.name ? c.name : `${c.name} · ${env.name}` })),
  )
  const approve = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.POST('/api/requests/{request_id}/approve', {
          params: { path: { request_id: request.id } },
          body: { target_cluster_id: clusterId ?? 0, overrides: request.overrides, comment: comment || null },
        }),
      ),
    onSuccess: (saved) => {
      void message.success(t('{number} approved: the setup plan is ready', { number: saved.number }))
      setConfirming(false)
      queryClient.setQueryData(['request', saved.id], saved)
      void queryClient.invalidateQueries({ queryKey: ['requests'] })
    },
  })
  const open = ['submitted', 'in_review', 'approved', 'provisioning'].includes(request.status)

  return (
    <Flex vertical gap={12} style={{ maxWidth: 900 }}>
      <Typography.Paragraph>
        {t("Setting it up ends the project's access on the cluster: its API keys are invalidated, and its roles and role mapping are removed. Nothing is deleted from its data: it stays until the DBA team deletes it.")}
      </Typography.Paragraph>
      {open && (
        <Alert
          type={accessOn.length > 1 ? 'warning' : 'info'}
          showIcon
          title={
            accessOn.length
              ? t('ES Manager last saw access it made for the project on: {clusters}', { clusters: accessOn.map((c) => c.name).join(', ') })
              : t('ES Manager sees no access it made for the project on its clusters: the plan will find nothing to remove.')
          }
          description={
            accessOn.length > 1
              ? t('A retire request ends the access on one cluster. The project is retired when no cluster has its access: after this one, open a retire request for each of the others.')
              : undefined
          }
        />
      )}
      {admin && open && (
        <Flex gap={8} wrap align="center">
          <Typography.Text>{t('Cluster')}</Typography.Text>
          <Select
            value={clusterId ?? undefined}
            options={clusters}
            loading={fleet.isPending}
            onChange={(value: number) => setClusterId(value)}
            style={{ minWidth: 280 }}
            placeholder={t('Choose the cluster')}
          />
          <Button type="primary" icon={<StopOutlined />} disabled={!clusterId} onClick={() => setConfirming(true)}>
            {request.status === 'approved' || request.status === 'provisioning' ? t('Approve again with these choices') : t('Approve')}
          </Button>
        </Flex>
      )}
      {request.status === 'active' && request.project_retired && (
        <Alert type="success" showIcon icon={<CheckCircleOutlined />} title={t("Done: the project's access is off. Its data stays until the DBA team deletes it.")} />
      )}
      {request.status === 'active' && !request.project_retired && (
        <Alert
          type="warning"
          showIcon
          title={t('Done on this cluster. The project still has access on: {clusters}', { clusters: others.map((c) => c.name).join(', ') || '–' })}
          description={t('It is retired when no cluster has its access: open a retire request for each, from the project’s page.')}
        />
      )}
      <Modal
        open={confirming}
        title={t('Approve {number}?', { number: request.number })}
        okText={t('Approve')}
        confirmLoading={approve.isPending}
        onOk={() => approve.mutate()}
        onCancel={() => setConfirming(false)}
      >
        <Typography.Paragraph>{t('The plan ends its access. You set it up from the Setup tab, after a dry run.')}</Typography.Paragraph>
        {approve.isError && <Alert type="error" showIcon title={approve.error.message} style={{ marginBottom: 12 }} />}
        <Input.TextArea rows={2} value={comment} onChange={(e) => setComment(e.target.value)} placeholder={t('A note for the team (optional)')} />
      </Modal>
    </Flex>
  )
}

interface RetireValues {
  title: string
  reason: string
  data?: string
}

/** A retire request's own form: why the project stops, and what the team wants for its data. */
export function RetireForm({ request }: { request: OnboardingRequest }) {
  const { message } = App.useApp()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [form] = Form.useForm<RetireValues>()
  const save = useMutation({
    mutationFn: async (values: RetireValues) =>
      unwrap(
        await api.PUT('/api/requests/{request_id}', {
          params: { path: { request_id: request.id } },
          body: {
            title: values.title,
            form: { ...request.form, retire: { reason: values.reason.trim(), data: values.data?.trim() || null } },
          },
        }),
      ),
    onSuccess: (saved) => queryClient.setQueryData(['request', saved.id], saved),
  })
  const send = useMutation({
    mutationFn: async (values: RetireValues) => {
      await save.mutateAsync(values)
      return unwrap(
        await api.POST('/api/requests/{request_id}/transition', {
          params: { path: { request_id: request.id } },
          body: { action: 'submit' },
        }),
      )
    },
    onSuccess: (sent) => {
      void message.success(t('{number} sent to the DBA team', { number: sent.number }))
      queryClient.setQueryData(['request', sent.id], sent)
      void queryClient.invalidateQueries({ queryKey: ['requests'] })
      void navigate(`/requests/${sent.id}`)
    },
  })
  const error = save.error ?? send.error
  return (
    <Flex vertical gap={16} style={{ maxWidth: 800 }}>
      <Breadcrumb items={[{ title: <Link to="/requests">{t('Requests')}</Link> }, { title: request.number }]} />
      <Typography.Title level={3} style={{ margin: 0 }}>
        {t('Retire {project}', { project: request.project_slug ?? '' })}
      </Typography.Title>
      <Alert
        type="info"
        showIcon
        title={t('The data stays.')}
        description={t("When the DBA team sets this up, the project's API keys stop working and its roles and role mappings are removed. Its data, templates and policies stay: only the DBA team deletes data, and the project's report lists all of it.")}
      />
      <Form<RetireValues>
        form={form}
        layout="vertical"
        initialValues={{ title: request.title, reason: request.form.retire?.reason ?? '', data: request.form.retire?.data ?? '' }}
        onFinish={(values) => send.mutate(values)}
      >
        <Form.Item label={t('Title')} name="title" rules={[{ required: true, whitespace: true, message: t('Required') }]}>
          <Input maxLength={200} />
        </Form.Item>
        <Form.Item label={t('Why the project stops')} name="reason" rules={[{ required: true, whitespace: true, message: t('Say why, so the DBA team knows') }]}>
          <Input.TextArea rows={3} maxLength={4000} placeholder={t('For example: the service moved to another platform')} />
        </Form.Item>
        <Form.Item label={t('What the team wants for the data')} name="data" extra={t('For example: keep it until the end of the year. The DBA team decides.')}>
          <Input.TextArea rows={3} maxLength={4000} />
        </Form.Item>
        {error && <Alert type="error" showIcon title={error.message} style={{ marginBottom: 12 }} />}
        <Flex gap={8}>
          <Button type="primary" htmlType="submit" loading={send.isPending}>
            {t('Send for review')}
          </Button>
          <Button
            loading={save.isPending && !send.isPending}
            onClick={() =>
              void form.validateFields().then((values) => save.mutateAsync(values)).then(() => void message.success(t('Saved')), () => undefined)
            }
          >
            {t('Save draft')}
          </Button>
        </Flex>
      </Form>
    </Flex>
  )
}
