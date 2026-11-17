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
import { useAuth } from '../../auth/AuthContext'
import { dateTime } from '../../utils/format'
import { TIME_BASED } from './DatasetEditor'
import { PlanPanel } from './PlanPanel'
import { RecommendationPanel } from './RecommendationPanel'
import { RequestStatusTag, statusLabel } from './RequestTags'

type Action = 'submit' | 'start_review' | 'request_changes' | 'reject' | 'cancel'
const ASKS_WHY: Action[] = ['request_changes', 'reject']
const ACTION_LABEL: Record<Action, string> = {
  submit: 'Send for review',
  start_review: 'Start review',
  request_changes: 'Ask for changes',
  reject: 'Reject',
  cancel: 'Cancel request',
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
      <Card size="small" title="Project">
        <Descriptions
          size="small"
          column={{ xs: 1, sm: 2, lg: 3 }}
          items={[
            { label: 'Name', children: `${project.name || '–'} (${project.slug || '–'})` },
            { label: 'Team', children: project.team || '–' },
            { label: 'Criticality', children: project.criticality ?? 'medium' },
            {
              label: 'Classification',
              children: `${project.classification ?? 'internal'}${project.personal_data ? ', personal data' : ''}`,
            },
            { label: 'Needed by', children: request.form.target_date ?? '–' },
            { label: 'AD groups', children: (project.directory_groups ?? []).join(', ') || '–' },
            { label: 'Contacts', children: contacts.map((c) => `${c.name} (${c.role})`).join(', ') || '–', span: 3 },
            { label: 'What it is for', children: project.description || '–', span: 3 },
          ]}
        />
      </Card>
      <Card size="small" title="Data">
        <Table
          rowKey="name"
          size="small"
          pagination={false}
          dataSource={datasets}
          scroll={{ x: 800 }}
          columns={[
            { title: 'Dataset', dataIndex: 'name' },
            { title: 'Kind', dataIndex: 'use_case' },
            { title: 'Changed by id', dataIndex: 'updates', render: (v: boolean) => (v ? 'yes' : 'no') },
            {
              title: 'How much',
              key: 'volume',
              render: (_, d) =>
                TIME_BASED.has(d.use_case ?? 'logs') && !d.updates
                  ? `${d.docs_per_day?.toLocaleString() ?? '?'} docs/day${d.gb_per_day ? `, ${d.gb_per_day} GB/day` : ''}`
                  : `${d.total_docs?.toLocaleString() ?? '?'} docs${d.total_gb ? `, ${d.total_gb} GB` : ''}`,
            },
            { title: 'Kept (days)', dataIndex: 'retention_days', align: 'right' },
            { title: 'Fields', key: 'fields', align: 'right', render: (_, d) => d.fields?.length ?? 0 },
            { title: 'Written by', dataIndex: 'ingest' },
          ]}
        />
      </Card>
      <Card size="small" title="Access">
        <Descriptions
          size="small"
          column={{ xs: 1, sm: 2 }}
          items={[
            { label: 'Writer API key', children: access.writer_key ? 'yes' : 'no' },
            { label: 'Reader API key', children: access.reader_key ? 'yes' : 'no' },
            { label: 'The team reads in Kibana', children: access.kibana ? 'yes' : 'no' },
            { label: 'Other readers', children: (access.reader_groups ?? []).join(', ') || '–' },
            { label: 'Notes', children: request.form.notes || '–', span: 2 },
          ]}
        />
      </Card>
    </Flex>
  )
}

function Guide({ requestId }: { requestId: number }) {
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
                  aria-label={`Copy: ${code.label}`}
                  onClick={() =>
                    navigator.clipboard?.writeText(code.text ?? '').then(
                      () => void message.success('Copied'),
                      () => void message.info('Select the text and copy it'),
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
                <Typography.Text strong>{a.username ?? 'ES Manager'}</Typography.Text>{' '}
                {a.kind === 'status' ? `moved it to ${statusLabel(a.to_status as OnboardingRequest['status'])}` : 'wrote'}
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
          <Input.TextArea rows={3} value={body} onChange={(e) => setBody(e.target.value)} placeholder="Ask or answer a question" />
          <Button type="primary" disabled={!body.trim()} loading={comment.isPending} onClick={() => comment.mutate()} style={{ alignSelf: 'flex-start' }}>
            Comment
          </Button>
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
      <Breadcrumb items={[{ title: <Link to="/requests">Requests</Link> }, { title: r.number }]} />
      <Flex justify="space-between" align="start" wrap gap={12}>
        <div>
          <Flex gap={8} align="center" wrap>
            <Typography.Title level={3} style={{ margin: 0 }}>
              {r.title}
            </Typography.Title>
            <RequestStatusTag status={status} />
          </Flex>
          <Typography.Text type="secondary">
            {r.number} · asked by {r.requested_by ?? '–'} on {dateTime(r.created_at)}
            {r.project_id ? (
              <>
                {' · project '}
                <Link to={`/projects/${r.project_id}`}>{r.project_slug}</Link>
              </>
            ) : null}
            {r.target_cluster ? ` · on ${r.target_cluster}` : ''}
          </Typography.Text>
        </div>
        <Flex gap={8} wrap>
          {r.can_edit && (
            <Button icon={<EditOutlined />} onClick={() => void navigate(`/requests/${r.id}/edit`)}>
              Edit
            </Button>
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
              {ACTION_LABEL[action]}
            </Button>
          ))}
        </Flex>
      </Flex>
      {move.isError && <Alert type="error" showIcon title={move.error.message} />}
      {r.can_edit && r.missing.length > 0 && (
        <Alert type="warning" showIcon title={`Still missing: ${r.missing.slice(0, 4).join('; ')}${r.missing.length > 4 ? '…' : ''}`} />
      )}
      {status === 'active' && (
        <Alert type="success" showIcon title="Set up: everything is on the cluster. The Guide tab explains how to use it." />
      )}

      <Tabs
        activeKey={tab}
        onChange={(key) => setParams({ tab: key }, { replace: true })}
        items={[
          { key: 'request', label: 'Request', children: <Summary request={r} /> },
          {
            key: 'recommendation',
            label: admin ? 'Review' : 'Recommendation',
            children: <RecommendationPanel key={`${r.id}-${r.target_cluster_id}`} request={r} admin={admin} />,
          },
          ...(admin && r.plan
            ? [{ key: 'setup', label: 'Setup', children: <PlanPanel request={r} plan={r.plan} /> }]
            : []),
          ...(approved ? [{ key: 'guide', label: 'Guide', children: <Guide requestId={r.id} /> }] : []),
          {
            key: 'conversation',
            label: `Conversation (${r.activity.filter((a) => a.kind === 'comment').length})`,
            children: <Conversation request={r} canComment={canComment} />,
          },
        ]}
      />

      <Modal
        open={asking !== null}
        title={asking ? ACTION_LABEL[asking] : ''}
        okText={asking ? ACTION_LABEL[asking] : 'OK'}
        okButtonProps={{ danger: asking === 'reject', disabled: asking !== 'cancel' && !why.trim() }}
        confirmLoading={move.isPending}
        onOk={() => asking && move.mutate({ action: asking, comment: why })}
        onCancel={() => setAsking(null)}
      >
        <Typography.Paragraph>
          {asking === 'cancel' ? 'The request stops here. Say why (optional).' : 'Say why, so the team knows what to do.'}
        </Typography.Paragraph>
        <Input.TextArea rows={3} value={why} onChange={(e) => setWhy(e.target.value)} />
      </Modal>
    </Flex>
  )
}
