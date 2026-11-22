import { CopyOutlined, EditOutlined, SendOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  App,
  Breadcrumb,
  Button,
  Card,
  Descriptions,
  Flex,
  Input,
  Modal,
  Skeleton,
  Table,
  Tabs,
  Timeline,
  Typography,
} from 'antd'
import { useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { api, type GuideSection, type OnboardingRequest, unwrap } from '../../api/client'
import { RelatedGuides } from '../guides/shared'
import { useAuth } from '../../auth/AuthContext'
import { dateTime } from '../../utils/format'
import { TIME_BASED } from './DatasetEditor'
import { PlanPanel } from './PlanPanel'
import { RecommendationPanel } from './RecommendationPanel'
import { ChangesCard, RetireCard, RetireReview } from './ChangeRetire'
import { KindTag, RequestStatusTag, statusLabel } from './RequestTags'
import { msg, t, tx } from '../../i18n'

type Action = 'submit' | 'start_review' | 'request_changes' | 'reject' | 'cancel'
const ASKS_WHY: Action[] = ['request_changes', 'reject']
const ACTION_LABEL: Record<Action, string> = {
  submit: msg('Send for review'),
  start_review: msg('Start review'),
  request_changes: msg('Ask for changes'),
  reject: msg('Reject'),
  cancel: msg('Cancel request'),
}

type ProjectSpec = NonNullable<OnboardingRequest['form']['project']>
type AccessSpec = NonNullable<OnboardingRequest['form']['access']>

function Summary({ request }: { request: OnboardingRequest }) {
  const project: Partial<ProjectSpec> = request.form.project ?? {}
  const access: Partial<AccessSpec> = request.form.access ?? {}
  const datasets = request.form.datasets ?? []
  const contacts = project.contacts ?? []
  return (
    <Flex vertical gap={12}>
      <Card size="small" title={t('Project')}>
        <Descriptions
          size="small"
          column={{ xs: 1, sm: 2, lg: 3 }}
          items={[
            { label: t('Name'), children: `${project.name || '–'} (${project.slug || '–'})` },
            { label: t('Team'), children: project.team || '–' },
            { label: t('Criticality'), children: t(project.criticality ?? 'medium') },
            {
              label: t('Classification'),
              children: project.personal_data
                ? t('{classification}, personal data', { classification: t(project.classification ?? 'internal') })
                : t(project.classification ?? 'internal'),
            },
            { label: t('Needed by'), children: request.form.target_date ?? '–' },
            { label: t('AD groups'), children: (project.directory_groups ?? []).join(', ') || '–' },
            { label: t('Contacts'), children: contacts.map((c) => `${c.name} (${c.role})`).join(', ') || '–', span: 3 },
            { label: t('What it is for'), children: project.description || '–', span: 3 },
          ]}
        />
      </Card>
      <Card size="small" title={t('Data')}>
        <Table
          rowKey="name"
          size="small"
          pagination={false}
          dataSource={datasets}
          scroll={{ x: 800 }}
          columns={[
            { title: t('Dataset'), dataIndex: 'name' },
            { title: t('Kind'), dataIndex: 'use_case' },
            { title: t('Changed by id'), dataIndex: 'updates', render: (v: boolean) => (v ? t('yes') : t('no')) },
            {
              title: t('How much'),
              key: 'volume',
              render: (_, d) =>
                TIME_BASED.has(d.use_case ?? 'logs') && !d.updates
                  ? d.gb_per_day
                    ? t('{docs} docs/day, {gb} GB/day', { docs: d.docs_per_day?.toLocaleString('en-US') ?? '?', gb: d.gb_per_day })
                    : t('{docs} docs/day', { docs: d.docs_per_day?.toLocaleString('en-US') ?? '?' })
                  : d.total_gb
                    ? t('{docs} docs, {gb} GB', { docs: d.total_docs?.toLocaleString('en-US') ?? '?', gb: d.total_gb })
                    : t('{docs} docs', { docs: d.total_docs?.toLocaleString('en-US') ?? '?' }),
            },
            { title: t('Kept (days)'), dataIndex: 'retention_days', align: 'right' },
            { title: t('Fields'), key: 'fields', align: 'right', render: (_, d) => d.fields?.length ?? 0 },
            { title: t('Written by'), dataIndex: 'ingest' },
          ]}
        />
      </Card>
      <Card size="small" title={t('Access')}>
        <Descriptions
          size="small"
          column={{ xs: 1, sm: 2 }}
          items={[
            { label: t('Writer API key'), children: access.writer_key ? t('yes') : t('no') },
            { label: t('Reader API key'), children: access.reader_key ? t('yes') : t('no') },
            { label: t('The team reads in Kibana'), children: access.kibana ? t('yes') : t('no') },
            { label: t('Other readers'), children: (access.reader_groups ?? []).join(', ') || '–' },
            { label: t('Notes'), children: request.form.notes || '–', span: 2 },
          ]}
        />
      </Card>
    </Flex>
  )
}

function Guide({ requestId, ingest }: { requestId: number; ingest: string[] }) {
  const { message } = App.useApp()
  const guide = useQuery({
    queryKey: ['guide', requestId],
    queryFn: async (): Promise<GuideSection[]> =>
      unwrap(await api.GET('/api/requests/{request_id}/guide', { params: { path: { request_id: requestId } } })),
  })
  if (guide.isPending) return <Skeleton active />
  if (guide.isError) return <Alert type="error" showIcon title={guide.error.message} />
  return (
    <Flex vertical gap={12} style={{ maxWidth: 900 }}>
      {guide.data.map((section) => (
        <Card key={section.title} size="small" title={section.title}>
          {section.text.map((p) => (
            <Typography.Paragraph key={p}>{p}</Typography.Paragraph>
          ))}
          {section.code.map((code) => (
            <div key={code.label} style={{ marginBottom: 12 }}>
              <Flex justify="space-between" align="center">
                <Typography.Text type="secondary">{code.label}</Typography.Text>
                <Button
                  size="small"
                  type="text"
                  icon={<CopyOutlined />}
                  aria-label={t('Copy: {label}', { label: code.label })}
                  onClick={() =>
                    navigator.clipboard?.writeText(code.text ?? '').then(
                      () => void message.success(t('Copied')),
                      () => void message.info(t('Select the text and copy it')),
                    )
                  }
                />
              </Flex>
              <pre style={{ margin: 0, padding: 8, overflow: 'auto', fontSize: 12, background: 'var(--esm-code-bg, rgba(127,127,127,0.08))' }}>
                {code.text}
              </pre>
            </div>
          ))}
        </Card>
      ))}
      <RelatedGuides tags={ingest} title={t('More guides for the way you write your data')} />
    </Flex>
  )
}

function Conversation({ request, canComment }: { request: OnboardingRequest; canComment: boolean }) {
  const queryClient = useQueryClient()
  const [body, setBody] = useState('')
  const comment = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST('/api/requests/{request_id}/comments', { params: { path: { request_id: request.id } }, body: { body } })),
    onSuccess: (saved) => {
      setBody('')
      queryClient.setQueryData(['request', saved.id], saved)
    },
  })
  return (
    <Flex vertical gap={12} style={{ maxWidth: 800 }}>
      <Timeline
        items={request.activity.map((a) => ({
          key: a.id,
          content: (
            <Flex vertical gap={2}>
              <Typography.Text>
                {a.kind === 'status'
                  ? tx('{user} moved it to {status}', {
                      user: <Typography.Text strong>{a.username ?? 'ES Manager'}</Typography.Text>,
                      status: statusLabel(a.to_status as OnboardingRequest['status']),
                    })
                  : tx('{user} wrote', { user: <Typography.Text strong>{a.username ?? 'ES Manager'}</Typography.Text> })}
                <Typography.Text type="secondary"> · {dateTime(a.created_at)}</Typography.Text>
              </Typography.Text>
              {a.body && <Typography.Paragraph style={{ whiteSpace: 'pre-wrap', margin: 0 }}>{a.body}</Typography.Paragraph>}
            </Flex>
          ),
        }))}
      />
      {canComment && (
        <Flex vertical gap={8}>
          {comment.isError && <Alert type="error" showIcon title={comment.error.message} />}
          <Input.TextArea rows={3} value={body} onChange={(e) => setBody(e.target.value)} placeholder={t('Ask or answer a question')} />
          <Button type="primary" disabled={!body.trim()} loading={comment.isPending} onClick={() => comment.mutate()} style={{ alignSelf: 'flex-start' }}>{t('Comment')}</Button>
        </Flex>
      )}
    </Flex>
  )
}

/** One request: what the team asked for, the recommendation, the setup, the guide and the conversation. */
export function RequestPage() {
  const { requestId } = useParams()
  const id = Number(requestId)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { message } = App.useApp()
  const { user, hasRole } = useAuth()
  const [params, setParams] = useSearchParams()
  const [asking, setAsking] = useState<Action | null>(null)
  const [why, setWhy] = useState('')
  const admin = hasRole('admin')

  const request = useQuery({
    queryKey: ['request', id],
    queryFn: async (): Promise<OnboardingRequest> =>
      unwrap(await api.GET('/api/requests/{request_id}', { params: { path: { request_id: id } } })),
  })
  const move = useMutation({
    mutationFn: async ({ action, comment }: { action: Action; comment?: string }) =>
      unwrap(
        await api.POST('/api/requests/{request_id}/transition', {
          params: { path: { request_id: id } },
          body: { action, comment: comment || null },
        }),
      ),
    onSuccess: (saved) => {
      void message.success(`${saved.number}: ${statusLabel(saved.status)}`)
      queryClient.setQueryData(['request', saved.id], saved)
      void queryClient.invalidateQueries({ queryKey: ['requests'] })
      void queryClient.invalidateQueries({ queryKey: ['request-counts'] })
      setAsking(null)
      setWhy('')
    },
  })

  if (request.isPending) return <Skeleton active />
  if (request.isError) return <Alert type="error" showIcon title={request.error.message} />
  const r = request.data
  const mine = r.requested_by === user?.username
  const status = r.status
  const actions: Action[] = []
  if (r.can_edit) actions.push('submit')
  if (admin && status === 'submitted') actions.push('start_review')
  if (admin && ['submitted', 'in_review', 'approved'].includes(status)) actions.push('request_changes', 'reject')
  if ((mine || admin) && ['draft', 'submitted', 'in_review', 'changes_requested', 'approved'].includes(status)) actions.push('cancel')
  const approved = ['approved', 'provisioning', 'active'].includes(status)
  const canComment = admin || (!hasRole('viewer') && Boolean(user))
  const tab = params.get('tab') ?? (admin && r.plan && approved ? 'setup' : 'request')

  const run = (action: Action) => {
    if (ASKS_WHY.includes(action) || action === 'cancel') setAsking(action)
    else move.mutate({ action })
  }

  return (
    <Flex vertical gap={16}>
      <Breadcrumb items={[{ title: <Link to="/requests">{t('Requests')}</Link> }, { title: r.number }]} />
      <Flex justify="space-between" align="start" wrap gap={12}>
        <div>
          <Flex gap={8} align="center" wrap>
            <Typography.Title level={3} style={{ margin: 0 }}>
              {r.title}
            </Typography.Title>
            <span data-tour="request-status">
              <RequestStatusTag status={status} />
            </span>
            <KindTag kind={r.kind} />
          </Flex>
          <Typography.Text type="secondary">
            {t('{number} · asked by {user} on {date}', { number: r.number, user: r.requested_by ?? '–', date: dateTime(r.created_at) })}
            {r.project_id ? (
              <>
                {' · '}
                {tx('project {project}', { project: <Link to={`/projects/${r.project_id}`}>{r.project_slug}</Link> })}
              </>
            ) : null}
            {r.target_cluster ? ` · ${t('on {cluster}', { cluster: r.target_cluster })}` : ''}
            {r.base_number ? ` · ${t('starts from {number}', { number: r.base_number })}` : ''}
          </Typography.Text>
        </div>
        <Flex gap={8} wrap data-tour="request-actions">
          {r.can_edit && (
            <Button icon={<EditOutlined />} onClick={() => void navigate(`/requests/${r.id}/edit`)}>{t('Edit')}</Button>
          )}
          {actions.map((action) => (
            <Button
              key={action}
              type={action === 'submit' || action === 'start_review' ? 'primary' : 'default'}
              danger={action === 'reject'}
              icon={action === 'submit' ? <SendOutlined /> : undefined}
              disabled={action === 'submit' && r.missing.length > 0}
              loading={move.isPending && move.variables?.action === action}
              onClick={() => run(action)}
            >
              {t(ACTION_LABEL[action])}
            </Button>
          ))}
        </Flex>
      </Flex>
      {move.isError && <Alert type="error" showIcon title={move.error.message} />}
      {r.can_edit && r.missing.length > 0 && (
        <Alert type="warning" showIcon title={t('Still missing: {items}', { items: r.missing.slice(0, 4).join('; ') + (r.missing.length > 4 ? '…' : '') })} />
      )}
      {status === 'active' && r.kind === 'new' && (
        <Alert type="success" showIcon title={t('Set up: everything is on the cluster. The Guide tab explains how to use it.')} />
      )}
      {status === 'active' && r.kind === 'change' && (
        <Alert type="success" showIcon title={t('Set up: the changes are on the cluster. The Guide tab shows the setup as it is now.')} />
      )}
      {r.project_retired && (
        <Alert type="info" showIcon title={t("The project is retired: its access is off, and its data stays until the DBA team deletes it.")} />
      )}

      <div data-tour="request-tabs">
      <Tabs
        activeKey={tab}
        onChange={(key) => setParams({ tab: key }, { replace: true })}
        items={[
          {
            key: 'request',
            label: t('Request'),
            children: (
              <>
                {r.kind === 'change' && <ChangesCard request={r} />}
                {r.kind === 'retire' && <RetireCard request={r} />}
                <Summary request={r} />
              </>
            ),
          },
          {
            key: 'recommendation',
            label: admin ? t('Review') : r.kind === 'retire' ? t('What happens') : t('Recommendation'),
            children:
              r.kind === 'retire' ? (
                <RetireReview request={r} admin={admin} />
              ) : (
                <RecommendationPanel key={`${r.id}-${r.target_cluster_id}`} request={r} admin={admin} />
              ),
          },
          ...(admin && r.plan
            ? [{ key: 'setup', label: t('Setup'), children: <PlanPanel request={r} plan={r.plan} /> }]
            : []),
          ...(approved && r.kind !== 'retire' ? [{ key: 'guide', label: t('Guide'), children: <Guide requestId={r.id} ingest={(r.form.datasets ?? []).map((d) => d.ingest ?? '')} /> }] : []),
          {
            key: 'conversation',
            label: t('Conversation ({count})', { count: r.activity.filter((a) => a.kind === 'comment').length }),
            children: <Conversation request={r} canComment={canComment} />,
          },
        ]}
      />
      </div>

      <Modal
        open={asking !== null}
        title={asking ? t(ACTION_LABEL[asking]) : ''}
        okText={asking ? t(ACTION_LABEL[asking]) : t('OK')}
        okButtonProps={{ danger: asking === 'reject', disabled: asking !== 'cancel' && !why.trim() }}
        confirmLoading={move.isPending}
        onOk={() => asking && move.mutate({ action: asking, comment: why })}
        onCancel={() => setAsking(null)}
      >
        <Typography.Paragraph>
          {asking === 'cancel' ? t('The request stops here. Say why (optional).') : t('Say why, so the team knows what to do.')}
        </Typography.Paragraph>
        <Input.TextArea rows={3} value={why} onChange={(e) => setWhy(e.target.value)} />
      </Modal>
    </Flex>
  )
}
