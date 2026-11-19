import { CheckOutlined, CopyOutlined, EyeInvisibleOutlined, UndoOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Flex, Form, Input, Modal, Select, Table, Tag, Tooltip, Typography } from 'antd'
import { useState } from 'react'
import { Link } from 'react-router'

import { type AdvisorFinding, api, unwrap } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { ago, dateTime } from '../utils/format'
import { SeverityTag } from './StatusTags'
import { msg, t } from '../i18n'

export const CATEGORY: Record<string, string> = {
  sharding: msg('Shards'),
  lifecycle: msg('Lifecycle'),
  mappings: msg('Mappings'),
  modes: msg('Index modes'),
  resilience: msg('Resilience'),
  security: msg('Security'),
  governance: msg('Ownership'),
}

const STATUS: Record<string, { label: string; color?: string }> = {
  open: { label: msg('open'), color: 'processing' },
  acknowledged: { label: msg('acknowledged'), color: 'gold' },
  suppressed: { label: msg('suppressed') },
  resolved: { label: msg('resolved'), color: 'success' },
}

export function FindingStatus({ finding }: { finding: AdvisorFinding }) {
  const s = STATUS[finding.status] ?? { label: finding.status }
  const why = finding.status_by
    ? t('{status} by {user} {when}', { status: t(s.label), user: finding.status_by, when: ago(finding.status_at) }) +
      (finding.status_note ? `: ${finding.status_note}` : '')
    : undefined
  return (
    <Tooltip title={why}>
      <Tag color={s.color}>{t(s.label)}</Tag>
    </Tooltip>
  )
}

const SUPPRESS_FOR = [
  { value: 7, label: msg('For a week') },
  { value: 30, label: msg('For a month') },
  { value: 90, label: msg('For three months') },
  { value: 0, label: msg('Until someone reopens it') },
]

function Actions({ finding, onChanged }: { finding: AdvisorFinding; onChanged: () => void }) {
  const { message } = App.useApp()
  const [suppressing, setSuppressing] = useState(false)
  const [form] = Form.useForm<{ note?: string; days: number }>()
  const change = useMutation({
    mutationFn: async (body: { action: 'acknowledge' | 'suppress' | 'reopen'; note?: string | null; until?: string | null }) =>
      unwrap(await api.POST('/api/advisor/findings/{finding_id}/status', { params: { path: { finding_id: finding.id } }, body })),
    onSuccess: () => {
      void message.success(t('Saved'))
      setSuppressing(false)
      onChanged()
    },
    onError: (err) => void message.error(err.message),
  })
  if (finding.status === 'resolved') return null
  return (
    <Flex gap={8} wrap>
      {finding.status !== 'acknowledged' && (
        <Button size="small" icon={<CheckOutlined />} onClick={() => change.mutate({ action: 'acknowledge' })}>{t('Acknowledge')}</Button>
      )}
      {finding.status !== 'suppressed' && (
        <Button size="small" icon={<EyeInvisibleOutlined />} onClick={() => setSuppressing(true)}>{t('Suppress…')}</Button>
      )}
      {finding.status !== 'open' && (
        <Button size="small" icon={<UndoOutlined />} onClick={() => change.mutate({ action: 'reopen' })}>{t('Reopen')}</Button>
      )}
      <Modal
        open={suppressing}
        title={t('Suppress this finding')}
        okText={t('Suppress')}
        confirmLoading={change.isPending}
        onCancel={() => setSuppressing(false)}
        onOk={() => form.submit()}
      >
        <Typography.Paragraph type="secondary">{t('It stays out of the list and of notifications. When the problem goes away it resolves; when the time is up it opens again.')}</Typography.Paragraph>
        <Form
          form={form}
          layout="vertical"
          initialValues={{ days: 30 }}
          onFinish={(values) =>
            change.mutate({
              action: 'suppress',
              note: values.note || null,
              until: values.days ? new Date(Date.now() + values.days * 86_400_000).toISOString() : null,
            })
          }
        >
          <Form.Item label={t('How long')} name="days">
            <Select options={SUPPRESS_FOR.map((o) => ({ ...o, label: t(o.label) }))} />
          </Form.Item>
          <Form.Item label={t('Why (shown to the team)')} name="note">
            <Input.TextArea rows={2} maxLength={1000} />
          </Form.Item>
        </Form>
      </Modal>
    </Flex>
  )
}

/** What a finding means, how to fix it, and (admins) what to do with it. */
export function FindingDetail({ finding, onChanged }: { finding: AdvisorFinding; onChanged: () => void }) {
  const { hasRole } = useAuth()
  const { message } = App.useApp()
  return (
    <Flex vertical gap={8} style={{ maxWidth: 1000 }}>
      <Typography.Text>{finding.detail}</Typography.Text>
      {finding.fix && (
        <div>
          <Flex justify="space-between" align="center">
            <Typography.Text type="secondary">{t('How to fix it (Kibana Dev Tools; ES Manager never runs it)')}</Typography.Text>
            <Button
              size="small"
              icon={<CopyOutlined />}
              onClick={() =>
                navigator.clipboard?.writeText(finding.fix ?? '').then(
                  () => void message.success(t('Copied')),
                  () => void message.info(t('Select the text and copy it')),
                )
              }
            >{t('Copy')}</Button>
          </Flex>
          <pre style={{ margin: '4px 0 0', padding: 8, fontSize: 12, background: 'rgba(0,0,0,0.04)', borderRadius: 4, whiteSpace: 'pre-wrap' }}>
            {finding.fix}
          </pre>
        </div>
      )}
      {finding.fix_note && <Typography.Text type="secondary">{finding.fix_note}</Typography.Text>}
      <Flex gap={16} wrap>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>{t('First seen {first_seen_at} · last seen {last_seen_at}', { first_seen_at: dateTime(finding.first_seen_at), last_seen_at: ago(finding.last_seen_at) })}
          {finding.reopened ? ` · ${t('came back {count} time(s)', { count: finding.reopened })}` : ''}
        </Typography.Text>
        {finding.family_id && <Link to={`/catalog/families/${finding.family_id}`}>{t('Index pattern')}</Link>}
        {finding.cluster_id && hasRole('viewer') && <Link to={`/clusters/${finding.cluster_id}`}>{t('Cluster')}</Link>}
      </Flex>
      {finding.status_by && (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {t('{status} by {user} {when}', { status: t(STATUS[finding.status]?.label ?? finding.status), user: finding.status_by, when: ago(finding.status_at) })}
          {finding.suppressed_until ? ` ${t('until {date}', { date: dateTime(finding.suppressed_until) })}` : ''}
          {finding.status_note ? `: ${finding.status_note}` : ''}
        </Typography.Text>
      )}
      {hasRole('admin') && <Actions finding={finding} onChanged={onChanged} />}
    </Flex>
  )
}

export interface FindingFilters {
  status?: 'active' | 'open' | 'acknowledged' | 'suppressed' | 'resolved' | 'all'
  severity?: 'info' | 'warning' | 'critical'
  category?: string
  cluster_id?: number
  project_id?: number
  q?: string
}

/** Findings, worst first; a row opens to the detail and the fix. */
export function FindingsTable({
  filters,
  showCluster = true,
  expandId,
}: {
  filters: FindingFilters
  showCluster?: boolean
  expandId?: number
}) {
  const queryClient = useQueryClient()
  const findings = useQuery({
    queryKey: ['findings', filters],
    queryFn: async () => unwrap(await api.GET('/api/advisor/findings', { params: { query: filters } })),
    refetchInterval: 60_000,
  })
  const changed = () => {
    void queryClient.invalidateQueries({ queryKey: ['findings'] })
    void queryClient.invalidateQueries({ queryKey: ['advisor-summary'] })
  }
  return (
    <Flex vertical gap={8}>
      {findings.isError && <Alert type="error" showIcon title={findings.error.message} />}
      <Table<AdvisorFinding>
        rowKey="id"
        size="middle"
        loading={findings.isPending}
        dataSource={findings.data ?? []}
        pagination={{ pageSize: 25, size: 'small', hideOnSinglePage: true }}
        scroll={{ x: 900 }}
        locale={{ emptyText: t('Nothing here: every check passes.') }}
        expandable={{
          defaultExpandedRowKeys: expandId ? [expandId] : [],
          expandedRowRender: (finding) => <FindingDetail finding={finding} onChanged={changed} />,
        }}
        columns={[
          { title: t('Severity'), dataIndex: 'severity', width: 120, render: (s: string) => <SeverityTag severity={s} /> },
          {
            title: t('Finding'),
            key: 'title',
            render: (_, f) => (
              <Flex vertical gap={2}>
                <Typography.Text>{f.title}</Typography.Text>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {t(CATEGORY[f.category] ?? f.category)} · {f.rule_title}
                </Typography.Text>
              </Flex>
            ),
          },
          ...(showCluster
            ? [
                {
                  title: t('Cluster'),
                  key: 'cluster',
                  width: 170,
                  render: (_: unknown, f: AdvisorFinding) =>
                    f.cluster ? (
                      <Flex gap={6} align="center">
                        {f.environment && <Tag>{f.environment}</Tag>}
                        {f.cluster}
                      </Flex>
                    ) : (
                      <Typography.Text type="secondary">{t('all clusters')}</Typography.Text>
                    ),
                },
              ]
            : []),
          {
            title: t('Project'),
            dataIndex: 'project',
            width: 130,
            render: (p: string | null) => (p ? <Tag color="blue">{p}</Tag> : <Typography.Text type="secondary">–</Typography.Text>),
          },
          {
            title: t('Since'),
            dataIndex: 'first_seen_at',
            width: 110,
            render: (v: string) => <Tooltip title={dateTime(v)}>{ago(v)}</Tooltip>,
          },
          { title: t('Status'), key: 'status', width: 130, render: (_, f) => <FindingStatus finding={f} /> },
        ]}
      />
    </Flex>
  )
}

/** A short list of findings (index pattern and project pages), each opening to its fix. */
export function FindingList({ findings, empty }: { findings: AdvisorFinding[] | undefined; empty?: string }) {
  const queryClient = useQueryClient()
  const [open, setOpen] = useState<number | null>(null)
  if (!findings) return null
  if (findings.length === 0) return empty ? <Typography.Text type="secondary">{empty}</Typography.Text> : null
  return (
    <Flex vertical gap={6}>
      {findings.map((f) => (
        <div key={f.id}>
          <Flex gap={8} align="center" wrap>
            <SeverityTag severity={f.severity} />
            <Button type="link" style={{ padding: 0, height: 'auto' }} onClick={() => setOpen(open === f.id ? null : f.id)}>
              {f.title}
            </Button>
          </Flex>
          {open === f.id && (
            <div style={{ margin: '6px 0 6px 8px' }}>
              <FindingDetail finding={f} onChanged={() => void queryClient.invalidateQueries()} />
            </div>
          )}
        </div>
      ))}
    </Flex>
  )
}
