import {
  CheckCircleFilled,
  CloseCircleFilled,
  CopyOutlined,
  DownloadOutlined,
  ExperimentOutlined,
  PlayCircleOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Dropdown, Flex, Form, Input, Modal, Table, Tag, Typography } from 'antd'
import { useState } from 'react'

import { api, type NewApiKey, type OnboardingRequest, type PlanStep, type ProvisioningPlan, unwrap } from '../../api/client'
import { STATUS } from '../../theme/viz'
import { dateTime } from '../../utils/format'
import { ActionTag } from './RequestTags'

const PLAN_STATUS: Record<string, { label: string; color?: string }> = {
  planned: { label: 'planned' },
  exported: { label: 'script downloaded: waiting for it to run', color: 'processing' },
  applied: { label: 'applied: checking the cluster', color: 'processing' },
  verified: { label: 'everything is on the cluster', color: 'success' },
  failed: { label: 'a step failed', color: 'error' },
}

function copy(text: string, done: () => void, fallback: () => void) {
  // The clipboard API needs HTTPS (or localhost); without it, select the text by hand.
  navigator.clipboard?.writeText(text).then(done, fallback)
}

function download(filename: string, content: string) {
  const url = URL.createObjectURL(new Blob([content], { type: 'text/plain' }))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}

function Verified({ step }: { step: PlanStep }) {
  if (step.verified === null || step.verified === undefined) return <Typography.Text type="secondary">–</Typography.Text>
  return (
    <span>
      {step.verified ? (
        <CheckCircleFilled style={{ color: STATUS.good, marginRight: 6 }} aria-label="on the cluster" />
      ) : (
        <CloseCircleFilled style={{ color: STATUS.critical, marginRight: 6 }} aria-label="not on the cluster" />
      )}
      {step.verify_detail}
    </span>
  )
}

/** The keys made by the apply: shown here once, never stored by the portal. */
function KeysModal({ keys, onClose }: { keys: NewApiKey[]; onClose: () => void }) {
  const { message } = App.useApp()
  return (
    <Modal
      open={keys.length > 0}
      title="New API keys: copy them now"
      onCancel={onClose}
      footer={<Button type="primary" onClick={onClose}>I copied them</Button>}
      closable={false}
      mask={{ closable: false }}
      width={720}
    >
      <Alert
        type="warning"
        showIcon
        title="Shown once. ES Manager does not keep them."
        description="Give each key to the team through a safe channel (a password manager or secret store), never by email or in a ticket."
        style={{ marginBottom: 12 }}
      />
      <Flex vertical gap={12}>
        {keys.map((key) => (
          <div key={key.id ?? key.name}>
            <Typography.Text strong>{key.name}</Typography.Text>
            <Typography.Text type="secondary" style={{ marginLeft: 8 }}>
              id {key.id}
              {key.expiration ? `, valid until ${dateTime(key.expiration)}` : ''}
            </Typography.Text>
            <Flex gap={8} style={{ marginTop: 4 }}>
              <Input readOnly value={key.encoded} style={{ fontFamily: 'monospace' }} aria-label={`API key ${key.name}`} />
              <Button
                icon={<CopyOutlined />}
                onClick={() =>
                  copy(key.encoded, () => void message.success('Key copied'), () => void message.info('Select the key and copy it'))
                }
              >
                Copy
              </Button>
            </Flex>
          </div>
        ))}
      </Flex>
    </Modal>
  )
}

/** Setting the request up: dry run, apply (or a script), and the check of the cluster. DBA team only. */
export function PlanPanel({ request, plan }: { request: OnboardingRequest; plan: ProvisioningPlan }) {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [applying, setApplying] = useState(false)
  const [keys, setKeys] = useState<NewApiKey[]>([])
  const [form] = Form.useForm<{ username: string; password: string }>()
  const path = { params: { path: { request_id: request.id } } }
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['request', request.id] })
    void queryClient.invalidateQueries({ queryKey: ['requests'] })
  }

  const dryRun = useMutation({
    mutationFn: async () => unwrap(await api.POST('/api/requests/{request_id}/plan/dry-run', path)),
    onSuccess: (result) => {
      void message.info(result.conflicts ? `${result.conflicts} conflict(s) to resolve first` : `${result.changes} change(s) to make`)
      refresh()
    },
  })
  const apply = useMutation({
    mutationFn: async (account: { username: string; password: string }) =>
      unwrap(await api.POST('/api/requests/{request_id}/plan/apply', { ...path, body: account })),
    onSuccess: (result) => {
      form.resetFields()
      setApplying(false)
      setKeys(result.keys)
      void message.success(result.plan.status === 'verified' ? 'Set up, and found on the cluster' : 'Applied')
      refresh()
    },
  })
  const script = useMutation({
    mutationFn: async (format: 'devtools' | 'curl') =>
      unwrap(await api.POST('/api/requests/{request_id}/plan/script', { ...path, body: { format } })),
    onSuccess: (result) => {
      download(result.filename, result.content)
      refresh()
    },
  })
  const verify = useMutation({
    mutationFn: async () => unwrap(await api.POST('/api/requests/{request_id}/plan/verify', path)),
    onSuccess: (result) => {
      void message.info(result.status === 'verified' ? 'Everything is on the cluster' : 'Not everything is on the cluster yet')
      refresh()
    },
  })
  const error = dryRun.error ?? script.error ?? verify.error
  const status = PLAN_STATUS[plan.status] ?? { label: plan.status }
  const busy = dryRun.isPending || apply.isPending || script.isPending || verify.isPending

  return (
    <Flex vertical gap={12}>
      <Flex gap={8} align="center" wrap>
        <Typography.Text>
          Plan for <Typography.Text strong>{plan.cluster}</Typography.Text>:
        </Typography.Text>
        <Tag color={status.color}>{status.label}</Tag>
        <Typography.Text type="secondary">
          {plan.dry_run_at ? `dry run ${dateTime(plan.dry_run_at)}` : 'no dry run yet'}
          {plan.applied_at ? ` · applied ${dateTime(plan.applied_at)} by ${plan.applied_by}` : ''}
          {plan.verified_at ? ` · checked ${dateTime(plan.verified_at)}` : ''}
        </Typography.Text>
      </Flex>
      {plan.warnings.map((w) => (
        <Alert key={w} type="warning" showIcon title={w} />
      ))}
      {plan.conflicts > 0 && (
        <Alert
          type="error"
          showIcon
          title={`${plan.conflicts} conflict(s): objects with these names exist and ES Manager does not manage them for this project.`}
          description="Rename or remove them on the cluster (or change the request), then run the dry run again."
        />
      )}
      {error && <Alert type="error" showIcon title={error.message} />}
      <Flex gap={8} wrap>
        <Button icon={<ExperimentOutlined />} loading={dryRun.isPending} disabled={busy} onClick={() => dryRun.mutate()}>
          Dry run
        </Button>
        <Button type="primary" icon={<PlayCircleOutlined />} disabled={busy || plan.status === 'verified'} onClick={() => setApplying(true)}>
          Apply…
        </Button>
        <Dropdown
          disabled={busy}
          menu={{
            items: [
              { key: 'devtools', label: 'For Kibana Dev Tools' },
              { key: 'curl', label: 'As a bash script (curl)' },
            ],
            onClick: ({ key }) => script.mutate(key as 'devtools' | 'curl'),
          }}
        >
          <Button icon={<DownloadOutlined />} loading={script.isPending}>
            Download script
          </Button>
        </Dropdown>
        <Button icon={<SafetyCertificateOutlined />} loading={verify.isPending} disabled={busy} onClick={() => verify.mutate()}>
          Check the cluster
        </Button>
      </Flex>
      <Typography.Text type="secondary">
        The dry run and the check use the portal's read-only account. After a script runs, ES Manager checks the cluster
        every 5 minutes and marks the request set up.
      </Typography.Text>
      <Table<PlanStep>
        rowKey="key"
        size="small"
        pagination={false}
        dataSource={plan.steps}
        scroll={{ x: 900 }}
        expandable={{
          expandedRowRender: (step) => (
            <Flex vertical gap={8}>
              {step.changed.length > 0 && (
                <Typography.Text>
                  Changes: <Typography.Text code>{step.changed.join(', ')}</Typography.Text>
                </Typography.Text>
              )}
              <pre style={{ margin: 0, maxHeight: 320, overflow: 'auto', fontSize: 12 }}>
                {`${step.method} ${step.path}\n${step.body ? JSON.stringify(step.body, null, 2) : ''}`}
              </pre>
            </Flex>
          ),
        }}
        columns={[
          {
            title: 'Step',
            key: 'step',
            render: (_, step) => (
              <Flex vertical gap={2}>
                <span>{step.title}</span>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {step.method} {step.path}
                </Typography.Text>
              </Flex>
            ),
          },
          {
            title: 'Dry run',
            key: 'action',
            render: (_, step) => (
              <Flex vertical gap={2}>
                <ActionTag action={step.action} warning={step.warning} />
                {step.reason && (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {step.reason}
                  </Typography.Text>
                )}
              </Flex>
            ),
          },
          {
            title: 'Applied',
            key: 'result',
            render: (_, step) =>
              step.result ? (
                <Flex vertical gap={2}>
                  <Tag color={step.result === 'done' ? 'success' : step.result === 'failed' ? 'error' : undefined}>{step.result}</Tag>
                  {step.result === 'failed' && <Typography.Text type="danger">{step.result_detail}</Typography.Text>}
                </Flex>
              ) : (
                <Typography.Text type="secondary">–</Typography.Text>
              ),
          },
          { title: 'On the cluster', key: 'verified', render: (_, step) => <Verified step={step} /> },
        ]}
      />
      <Modal
        open={applying}
        title={`Apply ${request.number} on ${plan.cluster}`}
        okText="Apply"
        confirmLoading={apply.isPending}
        onOk={() => form.submit()}
        onCancel={() => {
          form.resetFields()
          setApplying(false)
        }}
      >
        <Typography.Paragraph>
          Use an Elasticsearch account that may manage index templates, lifecycle policies, pipelines and security. It is
          used for this apply only and never stored. A fresh dry run runs first; conflicts stop the apply.
        </Typography.Paragraph>
        {apply.isError && <Alert type="error" showIcon title={apply.error.message} style={{ marginBottom: 12 }} />}
        <Form form={form} layout="vertical" onFinish={(values) => apply.mutate(values)}>
          <Form.Item label="User name" name="username" rules={[{ required: true, message: 'Enter the user name' }]}>
            <Input autoComplete="off" />
          </Form.Item>
          <Form.Item label="Password" name="password" rules={[{ required: true, message: 'Enter the password' }]}>
            <Input.Password autoComplete="new-password" />
          </Form.Item>
        </Form>
      </Modal>
      <KeysModal keys={keys} onClose={() => setKeys([])} />
    </Flex>
  )
}
