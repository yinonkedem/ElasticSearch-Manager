import {
  CheckCircleFilled,
  CloseCircleFilled,
  EditOutlined,
  EyeOutlined,
  MinusCircleOutlined,
  PlusCircleOutlined,
  QuestionCircleOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons'
import { Flex, Table, Tag, Typography } from 'antd'
import type { ReactNode } from 'react'

import type { AutomationStepResult } from '../../api/client'
import { msg, t } from '../../i18n'

const ACTIONS: Record<string, { color?: string; icon: ReactNode; label: string }> = {
  create: { color: 'processing', icon: <PlusCircleOutlined />, label: msg('create') },
  update: { color: 'gold', icon: <EditOutlined />, label: msg('update') },
  unchanged: { icon: <CheckCircleFilled />, label: msg('unchanged') },
  read: { icon: <EyeOutlined />, label: msg('read') },
  run: { color: 'purple', icon: <ThunderboltOutlined />, label: msg('runs on apply') },
  unknown: { color: 'warning', icon: <QuestionCircleOutlined />, label: msg('cannot check') },
}

const RESULTS: Record<string, { color?: string; icon: ReactNode; label: string }> = {
  done: { color: 'success', icon: <CheckCircleFilled />, label: msg('done') },
  skipped: { icon: <MinusCircleOutlined />, label: msg('skipped: unchanged') },
  failed: { color: 'error', icon: <CloseCircleFilled />, label: msg('failed') },
}

const RUNS: Record<string, { color?: string; icon: ReactNode; label: string }> = {
  applied: { color: 'success', icon: <CheckCircleFilled />, label: msg('applied') },
  failed: { color: 'error', icon: <CloseCircleFilled />, label: msg('a step failed') },
  checked: { icon: <EyeOutlined />, label: msg('dry run') },
}

function StatusTag({ table, value }: { table: Record<string, { color?: string; icon: ReactNode; label: string }>; value: string }) {
  const s = table[value] ?? { icon: null, label: value }
  return (
    <Tag color={s.color} icon={s.icon}>
      {t(s.label)}
    </Tag>
  )
}

export function RunStatusTag({ status }: { status: string }) {
  return <StatusTag table={RUNS} value={status} />
}

function Json({ value }: { value: unknown }) {
  return <pre style={{ margin: 0, maxHeight: 320, overflow: 'auto', fontSize: 12 }}>{typeof value === 'string' ? value : JSON.stringify(value, null, 2)}</pre>
}

/** The requests of a run: what the dry run found and what the apply did. */
export function StepsTable({ steps }: { steps: AutomationStepResult[] }) {
  const applied = steps.some((step) => step.result)
  return (
    <Table<AutomationStepResult>
      rowKey="number"
      size="small"
      pagination={false}
      dataSource={steps}
      scroll={{ x: 800 }}
      expandable={{
        expandedRowRender: (step) => (
          <Flex vertical gap={8}>
            <div>
              <Typography.Text type="secondary">{t('Request')}</Typography.Text>
              <Json value={`${step.method} ${step.path}${step.body === null || step.body === undefined ? '' : `\n${JSON.stringify(step.body, null, 2)}`}`} />
            </div>
            {step.current !== null && step.current !== undefined && (
              <div>
                <Typography.Text type="secondary">{t('On the cluster now')}</Typography.Text>
                <Json value={step.current} />
              </div>
            )}
            {step.response !== null && step.response !== undefined && (
              <div>
                <Typography.Text type="secondary">{t('Answer')}</Typography.Text>
                <Json value={step.response} />
              </div>
            )}
          </Flex>
        ),
      }}
      columns={[
        { title: '#', dataIndex: 'number', width: 48 },
        {
          title: t('Step'),
          key: 'step',
          render: (_, step) => (
            <Flex vertical gap={2}>
              <span>{step.title}</span>
              <Typography.Text type="secondary" style={{ fontSize: 12 }} code>
                {step.method} {step.path}
              </Typography.Text>
            </Flex>
          ),
        },
        {
          title: t('Dry run'),
          key: 'action',
          render: (_, step) =>
            step.action ? (
              <Flex vertical gap={2}>
                <StatusTag table={ACTIONS} value={step.action} />
                {(step.changed?.length ?? 0) > 0 && (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {t('Changes: {fields}', { fields: (step.changed ?? []).join(', ') })}
                  </Typography.Text>
                )}
                {step.reason && (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {step.reason}
                  </Typography.Text>
                )}
              </Flex>
            ) : (
              <Typography.Text type="secondary">–</Typography.Text>
            ),
        },
        ...(applied
          ? [
              {
                title: t('Applied'),
                key: 'result',
                render: (_: unknown, step: AutomationStepResult) =>
                  step.result ? (
                    <Flex vertical gap={2}>
                      <StatusTag table={RESULTS} value={step.result} />
                      {step.result_detail && <Typography.Text type="danger">{step.result_detail}</Typography.Text>}
                    </Flex>
                  ) : (
                    <Typography.Text type="secondary">{t('not run')}</Typography.Text>
                  ),
              },
            ]
          : []),
      ]}
    />
  )
}
