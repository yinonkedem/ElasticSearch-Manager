import {
  CheckCircleFilled,
  CloseCircleFilled,
  DownloadOutlined,
  ExperimentOutlined,
  PlayCircleOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Dropdown, Flex, Table, Tag, Typography } from 'antd'
import { useState } from 'react'

import { api, ApiError, type NewApiKey, type OnboardingRequest, type PlanStep, type ProvisioningPlan, unwrap } from '../../api/client'
import { forgetAccount, keepAccount } from '../../auth/applyAccount'
import { type ApplyChoice, ApplyAccountModal } from '../../components/ApplyAccountModal'
import { KeysModal } from '../../components/KeysModal'
import { STATUS } from '../../theme/viz'
import { dateTime } from '../../utils/format'
import { ActionTag } from './RequestTags'
import { msg, t, tx } from '../../i18n'

const PLAN_STATUS: Record<string, { label: string; color?: string }> = {
  planned: { label: msg('planned') },
  exported: { label: msg('script downloaded: waiting for it to run'), color: 'processing' },
  applied: { label: msg('applied: checking the cluster'), color: 'processing' },
  verified: { label: msg('everything is on the cluster'), color: 'success' },
  failed: { label: msg('a step failed'), color: 'error' },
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
        <CheckCircleFilled style={{ color: STATUS.good, marginInlineEnd: 6 }} aria-label={t('on the cluster')} />
      ) : (
        <CloseCircleFilled style={{ color: STATUS.critical, marginInlineEnd: 6 }} aria-label={t('not on the cluster')} />
      )}
      {step.verify_detail}
    </span>
  )
}

/** Setting the request up: dry run, apply (or a script), and the check of the cluster. DBA team only. */
export function PlanPanel({ request, plan }: { request: OnboardingRequest; plan: ProvisioningPlan }) {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [applying, setApplying] = useState(false)
  const [keys, setKeys] = useState<NewApiKey[]>([])
  const path = { params: { path: { request_id: request.id } } }
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['request', request.id] })
    void queryClient.invalidateQueries({ queryKey: ['requests'] })
  }

  const dryRun = useMutation({
    mutationFn: async () => unwrap(await api.POST('/api/requests/{request_id}/plan/dry-run', path)),
    onSuccess: (result) => {
      void message.info(result.conflicts ? t('{count} conflict(s) to resolve first', { count: result.conflicts }) : t('{count} change(s) to make', { count: result.changes }))
      refresh()
    },
  })
  const apply = useMutation({
    mutationFn: async ({ account }: ApplyChoice) =>
      unwrap(await api.POST('/api/requests/{request_id}/plan/apply', { ...path, body: account })),
    onError: (error) => {
      // An account Elasticsearch rejects is not kept (the server says 400 for a wrong password).
      if (error instanceof ApiError && error.status === 400) forgetAccount(plan.cluster_id)
    },
    onSuccess: (result, { account, keep }) => {
      if (keep) keepAccount(plan.cluster_id, account)
      setApplying(false)
      setKeys(result.keys)
      void message.success(result.plan.status === 'verified' ? t('Set up, and found on the cluster') : t('Applied'))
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
      void message.info(result.status === 'verified' ? t('Everything is on the cluster') : t('Not everything is on the cluster yet'))
      refresh()
    },
  })
  const error = dryRun.error ?? script.error ?? verify.error
  const status = PLAN_STATUS[plan.status] ?? { label: plan.status }
  const busy = dryRun.isPending || apply.isPending || script.isPending || verify.isPending

  return (
    <Flex vertical gap={12}>
      <Flex gap={8} align="center" wrap>
        <Typography.Text>{tx('Plan for {cluster}:', { cluster: <Typography.Text strong>{plan.cluster}</Typography.Text> })}</Typography.Text>
        <Tag color={status.color}>{t(status.label)}</Tag>
        <Typography.Text type="secondary">
          {[
            plan.dry_run_at ? t('dry run {when}', { when: dateTime(plan.dry_run_at) }) : t('no dry run yet'),
            plan.applied_at ? t('applied {when} by {user}', { when: dateTime(plan.applied_at), user: plan.applied_by }) : '',
            plan.verified_at ? t('checked {when}', { when: dateTime(plan.verified_at) }) : '',
          ]
            .filter(Boolean)
            .join(' · ')}
        </Typography.Text>
      </Flex>
      {plan.warnings.map((w) => (
        <Alert key={w} type="warning" showIcon title={w} />
      ))}
      {plan.conflicts > 0 && (
        <Alert
          type="error"
          showIcon
          title={t('{conflicts} conflict(s): objects with these names exist and ES Manager does not manage them for this project.', { conflicts: plan.conflicts })}
          description={t('Rename or remove them on the cluster (or change the request), then run the dry run again.')}
        />
      )}
      {error && <Alert type="error" showIcon title={error.message} />}
      <Flex gap={8} wrap>
        <Button icon={<ExperimentOutlined />} loading={dryRun.isPending} disabled={busy} onClick={() => dryRun.mutate()}>{t('Dry run')}</Button>
        <Button type="primary" icon={<PlayCircleOutlined />} disabled={busy || plan.status === 'verified'} onClick={() => setApplying(true)}>{t('Apply…')}</Button>
        <Dropdown
          disabled={busy}
          menu={{
            items: [
              { key: 'devtools', label: t('For Kibana Dev Tools') },
              { key: 'curl', label: t('As a bash script (curl)') },
            ],
            onClick: ({ key }) => script.mutate(key as 'devtools' | 'curl'),
          }}
        >
          <Button icon={<DownloadOutlined />} loading={script.isPending}>{t('Download script')}</Button>
        </Dropdown>
        <Button icon={<SafetyCertificateOutlined />} loading={verify.isPending} disabled={busy} onClick={() => verify.mutate()}>{t('Check the cluster')}</Button>
      </Flex>
      <Typography.Text type="secondary">{t("The dry run and the check use the portal's read-only account. After a script runs, press Check the cluster: when everything is there, the request is marked set up. (When the portal reads the clusters by itself, it also checks every 5 minutes.)")}</Typography.Text>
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
                <Typography.Text>{tx('Changes: {fields}', { fields: <Typography.Text code>{step.changed.join(', ')}</Typography.Text> })}</Typography.Text>
              )}
              <pre style={{ margin: 0, maxHeight: 320, overflow: 'auto', fontSize: 12 }}>
                {`${step.method} ${step.path}\n${step.body ? JSON.stringify(step.body, null, 2) : ''}`}
              </pre>
            </Flex>
          ),
        }}
        columns={[
          {
            title: t('Step'),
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
            title: t('Dry run'),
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
            title: t('Applied'),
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
          { title: t('On the cluster'), key: 'verified', render: (_, step) => <Verified step={step} /> },
        ]}
      />
      <ApplyAccountModal
        open={applying}
        clusterId={plan.cluster_id}
        title={t('Apply {number} on {cluster}', { number: request.number, cluster: plan.cluster })}
        description={
          request.kind === 'retire'
            ? t("Use an Elasticsearch account that may manage security and API keys (manage_security, manage_api_key). The server uses it for this apply only and never stores it. Nothing is deleted from the project's data.")
            : t('Use an Elasticsearch account that may manage index templates, lifecycle policies, pipelines and security. The server uses it for this apply only and never stores it. A fresh dry run runs first; conflicts stop the apply.')
        }
        loading={apply.isPending}
        error={apply.isError ? apply.error.message : null}
        onApply={(choice) => apply.mutate(choice)}
        onCancel={() => {
          apply.reset()
          setApplying(false)
        }}
      />
      <KeysModal keys={keys} onClose={() => setKeys([])} />
    </Flex>
  )
}
