import {
  CheckCircleFilled,
  ClockCircleOutlined,
  CloseCircleFilled,
  EditOutlined,
  ExclamationCircleFilled,
  MinusCircleOutlined,
  PlusCircleOutlined,
  SendOutlined,
  SyncOutlined,
  WarningFilled,
} from '@ant-design/icons'
import { Tag, Tooltip } from 'antd'
import type { ReactNode } from 'react'

import type { RequestStatus } from '../../api/client'

const STATUS: Record<RequestStatus, { label: string; color?: string; icon: ReactNode }> = {
  draft: { label: 'draft', icon: <EditOutlined /> },
  submitted: { label: 'waiting for review', color: 'processing', icon: <SendOutlined /> },
  in_review: { label: 'in review', color: 'processing', icon: <SyncOutlined /> },
  changes_requested: { label: 'changes requested', color: 'warning', icon: <ExclamationCircleFilled /> },
  approved: { label: 'approved', color: 'cyan', icon: <CheckCircleFilled /> },
  provisioning: { label: 'being set up', color: 'cyan', icon: <ClockCircleOutlined /> },
  active: { label: 'set up', color: 'success', icon: <CheckCircleFilled /> },
  rejected: { label: 'rejected', color: 'error', icon: <CloseCircleFilled /> },
  cancelled: { label: 'cancelled', icon: <MinusCircleOutlined /> },
}

export function statusLabel(status: RequestStatus): string {
  return STATUS[status]?.label ?? status
}

/** Where a request stands. Never color alone: every tag has an icon and words. */
export function RequestStatusTag({ status }: { status: RequestStatus }) {
  const s = STATUS[status] ?? { label: status, icon: null }
  return (
    <Tag color={s.color} icon={s.icon}>
      {s.label}
    </Tag>
  )
}

const ACTIONS: Record<string, { color?: string; icon: ReactNode; label: string }> = {
  create: { color: 'processing', icon: <PlusCircleOutlined />, label: 'create' },
  update: { color: 'gold', icon: <EditOutlined />, label: 'update' },
  unchanged: { icon: <CheckCircleFilled />, label: 'unchanged' },
  exists: { icon: <CheckCircleFilled />, label: 'exists' },
  conflict: { color: 'error', icon: <CloseCircleFilled />, label: 'conflict' },
}

/** What the dry run found for one step of a provisioning plan. */
export function ActionTag({ action, warning }: { action: string | null | undefined; warning?: boolean }) {
  if (!action) return <Tag>not checked</Tag>
  const a = ACTIONS[action] ?? { icon: null, label: action }
  return (
    <Tag color={warning ? 'warning' : a.color} icon={warning ? <WarningFilled /> : a.icon}>
      {a.label}
    </Tag>
  )
}

const FIT: Record<string, { color: string; icon: ReactNode; label: string }> = {
  good: { color: 'success', icon: <CheckCircleFilled />, label: 'fits' },
  tight: { color: 'warning', icon: <WarningFilled />, label: 'tight' },
  full: { color: 'error', icon: <CloseCircleFilled />, label: 'does not fit' },
}

/** How well a cluster can take a request: disk below the 85% watermark, and shards. */
export function FitTag({ level, reasons }: { level: string; reasons?: string[] }) {
  const f = FIT[level] ?? { color: 'default', icon: null, label: level }
  const tag = (
    <Tag color={f.color} icon={f.icon}>
      {f.label}
    </Tag>
  )
  return reasons && reasons.length > 0 ? <Tooltip title={reasons.join('; ')}>{tag}</Tooltip> : tag
}
