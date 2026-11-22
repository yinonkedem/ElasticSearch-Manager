import {
  CheckCircleFilled,
  ClockCircleOutlined,
  CloseCircleFilled,
  DeleteOutlined,
  EditOutlined,
  ExclamationCircleFilled,
  MinusCircleOutlined,
  PlusCircleOutlined,
  SendOutlined,
  StopOutlined,
  SwapOutlined,
  SyncOutlined,
  WarningFilled,
} from '@ant-design/icons'
import { Tag, Tooltip } from 'antd'
import type { ReactNode } from 'react'

import type { RequestKind, RequestStatus } from '../../api/client'
import { msg, t } from '../../i18n'

const STATUS: Record<RequestStatus, { label: string; color?: string; icon: ReactNode }> = {
  draft: { label: msg('draft'), icon: <EditOutlined /> },
  submitted: { label: msg('waiting for review'), color: 'processing', icon: <SendOutlined /> },
  in_review: { label: msg('in review'), color: 'processing', icon: <SyncOutlined /> },
  changes_requested: { label: msg('changes requested'), color: 'warning', icon: <ExclamationCircleFilled /> },
  approved: { label: msg('approved'), color: 'cyan', icon: <CheckCircleFilled /> },
  provisioning: { label: msg('being set up'), color: 'cyan', icon: <ClockCircleOutlined /> },
  active: { label: msg('set up'), color: 'success', icon: <CheckCircleFilled /> },
  rejected: { label: msg('rejected'), color: 'error', icon: <CloseCircleFilled /> },
  cancelled: { label: msg('cancelled'), icon: <MinusCircleOutlined /> },
}

export function statusLabel(status: RequestStatus): string {
  return t(STATUS[status]?.label ?? status)
}

/** Where a request stands. Never color alone: every tag has an icon and words. */
export function RequestStatusTag({ status }: { status: RequestStatus }) {
  const s = STATUS[status] ?? { label: status, icon: null }
  return (
    <Tag color={s.color} icon={s.icon}>
      {t(s.label)}
    </Tag>
  )
}

const ACTIONS: Record<string, { color?: string; icon: ReactNode; label: string }> = {
  create: { color: 'processing', icon: <PlusCircleOutlined />, label: msg('create') },
  update: { color: 'gold', icon: <EditOutlined />, label: msg('update') },
  unchanged: { icon: <CheckCircleFilled />, label: msg('unchanged') },
  exists: { icon: <CheckCircleFilled />, label: msg('exists') },
  conflict: { color: 'error', icon: <CloseCircleFilled />, label: msg('conflict') },
  delete: { color: 'red', icon: <DeleteOutlined />, label: msg('delete') },
}

/** What the dry run found for one step of a provisioning plan. */
export function ActionTag({ action, warning }: { action: string | null | undefined; warning?: boolean }) {
  if (!action) return <Tag>{t('not checked')}</Tag>
  const a = ACTIONS[action] ?? { icon: null, label: action }
  return (
    <Tag color={warning ? 'warning' : a.color} icon={warning ? <WarningFilled /> : a.icon}>
      {t(a.label)}
    </Tag>
  )
}

const FIT: Record<string, { color: string; icon: ReactNode; label: string }> = {
  good: { color: 'success', icon: <CheckCircleFilled />, label: msg('fits') },
  tight: { color: 'warning', icon: <WarningFilled />, label: msg('tight') },
  full: { color: 'error', icon: <CloseCircleFilled />, label: msg('does not fit') },
}

/** How well a cluster can take a request: disk below the 85% watermark, and shards. */
export function FitTag({ level, reasons }: { level: string; reasons?: string[] }) {
  const f = FIT[level] ?? { color: 'default', icon: null, label: level }
  const tag = (
    <Tag color={f.color} icon={f.icon}>
      {t(f.label)}
    </Tag>
  )
  return reasons && reasons.length > 0 ? <Tooltip title={reasons.join('; ')}>{tag}</Tooltip> : tag
}

const KINDS: Record<string, { color: string; icon: ReactNode; label: string }> = {
  change: { color: 'geekblue', icon: <SwapOutlined />, label: msg('change') },
  retire: { color: 'volcano', icon: <StopOutlined />, label: msg('retire') },
}

/** What a request asks for: a change to a project's setup, or its retirement (new requests have no tag). */
export function KindTag({ kind }: { kind: RequestKind | undefined }) {
  const k = kind ? KINDS[kind] : undefined
  if (!k) return null
  return (
    <Tag color={k.color} icon={k.icon}>
      {t(k.label)}
    </Tag>
  )
}
