import {
  ApiOutlined,
  KeyOutlined,
  QuestionCircleOutlined,
  RobotOutlined,
  SafetyOutlined,
  StopOutlined,
  ToolOutlined,
  UserOutlined,
  UserSwitchOutlined,
  WarningFilled,
} from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Space, Tag, Tooltip, Typography } from 'antd'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { api, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { ago, dateTime } from '../../utils/format'
import { msg, t, tx } from '../../i18n'

/** What kind of request, in words people use. */
export const CATEGORY: Record<string, string> = {
  read: msg('Searches and reads'),
  write: msg('Writes'),
  admin: msg('Admin changes'),
  security: msg('Security changes'),
  monitor: msg('Monitoring'),
  auth: msg('Sign-ins'),
  other: msg('Other'),
}
export const CATEGORY_ORDER = ['read', 'write', 'admin', 'security', 'monitor', 'auth', 'other']

const TYPE_ICON: Record<string, ReactNode> = {
  user: <UserOutlined />,
  api_key: <KeyOutlined />,
  service: <ApiOutlined />,
  anonymous: <QuestionCircleOutlined />,
  unknown: <QuestionCircleOutlined />,
}
const TYPE_LABEL: Record<string, string> = {
  user: msg('user'),
  api_key: msg('API key'),
  service: msg('service account'),
  anonymous: msg('anonymous'),
  unknown: msg('unknown'),
}

/** A user or API key: icon by kind, its name, and an API key's owner. */
export function PrincipalLabel({
  name,
  type,
  owner,
  onOpen,
}: {
  name: string
  type?: string | null
  owner?: string | null
  onOpen?: () => void
}) {
  const label = (
    <Space size={6}>
      <span aria-label={t(TYPE_LABEL[type ?? 'unknown'] ?? type ?? 'unknown')}>{TYPE_ICON[type ?? 'unknown'] ?? TYPE_ICON.unknown}</span>
      <span>{name}</span>
    </Space>
  )
  return (
    <Space size={6} wrap>
      {onOpen ? (
        <Button type="link" size="small" style={{ padding: 0, height: 'auto' }} onClick={onOpen}>
          {label}
        </Button>
      ) : (
        label
      )}
      {type === 'api_key' && owner && (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>{t('key of {owner}', { owner })}
        </Typography.Text>
      )}
    </Space>
  )
}

const KIND: Record<string, { label: string; color?: string; icon: ReactNode }> = {
  security: { label: msg('security change'), color: 'purple', icon: <SafetyOutlined /> },
  admin: { label: msg('admin change'), color: 'blue', icon: <ToolOutlined /> },
  denied: { label: msg('refused'), color: 'error', icon: <StopOutlined /> },
  failed: { label: msg('failed sign-in'), color: 'warning', icon: <WarningFilled /> },
  run_as: { label: msg('run as'), color: 'gold', icon: <UserSwitchOutlined /> },
}

/** Why an audit event was kept. Never color alone: an icon and words. */
export function KindTag({ kind }: { kind: string }) {
  const k = KIND[kind] ?? { label: kind, icon: null }
  return (
    <Tag color={k.color} icon={k.icon}>
      {t(k.label)}
    </Tag>
  )
}

export function RefusedCount({ value, failed = false }: { value: number; failed?: boolean }) {
  if (!value) return <Typography.Text type="secondary">0</Typography.Text>
  return (
    <Tag color={failed ? 'warning' : 'error'} icon={failed ? <WarningFilled /> : <StopOutlined />}>
      {value.toLocaleString('en-US')}
    </Tag>
  )
}

interface Actor {
  status?: string
  user?: string | null
  key?: string | null
  type?: string | null
  owner?: string | null
  ip?: string | null
  automatic?: boolean
  via?: string | null
  at?: string | null
  action?: string | null
  match?: string
  summary?: string | null
  candidates?: string[]
  reason?: string
}

/** Who made a change, from the audit logs. */
export function ActorCell({ actor, onOpen }: { actor?: Record<string, unknown> | null; onOpen?: (key: string) => void }) {
  const a = (actor ?? null) as Actor | null
  if (!a) return <Typography.Text type="secondary">–</Typography.Text>
  if (a.status === 'found' && a.user) {
    const how =
      a.match === 'time'
        ? t('Matched by time: the audit log does not name what changed, and only this account did that then.')
        : t('Matched by name in the audit log.')
    return (
      <Space direction="vertical" size={0}>
        <Space size={4} wrap>
          {a.automatic && (
            <Tooltip title={t("Elasticsearch did this itself (a lifecycle policy, a snapshot policy...), with this account's permissions.")}>
              <RobotOutlined aria-label={t('automatic')} />
            </Tooltip>
          )}
          <PrincipalLabel
            name={a.user}
            type={a.type}
            owner={a.owner}
            onOpen={onOpen && a.key ? () => onOpen(a.key as string) : undefined}
          />
          {a.via && <Tag>{t('via {via}', { via: a.via })}</Tag>}
        </Space>
        <Tooltip title={`${a.summary ?? a.action ?? ''} · ${dateTime(a.at)}. ${how}`}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {a.automatic ? t('automatic') : a.ip ? t('from {ip}', { ip: a.ip }) : ''}
            {a.match === 'time' ? ` · ${t('by time')}` : ''}
          </Typography.Text>
        </Tooltip>
      </Space>
    )
  }
  if (a.status === 'ambiguous') {
    return (
      <Tooltip title={t('Several accounts did this in that time; the audit log does not say which change was whose.')}>
        <Typography.Text>{t('one of {value}', { value: (a.candidates ?? []).join(', ') })}</Typography.Text>
      </Tooltip>
    )
  }
  if (a.status === 'automatic') {
    return (
      <Space size={4}>
        <RobotOutlined aria-hidden />
        <Typography.Text type="secondary">{t('Elasticsearch ({reason})', { reason: a.reason ?? t('automatic') })}</Typography.Text>
      </Space>
    )
  }
  return (
    <Tooltip title={t('The audit log was read past this change and holds no matching event (audit settings may leave such events out).')}>
      <Typography.Text type="secondary">{t('not in the audit log')}</Typography.Text>
    </Tooltip>
  )
}

export function useAuditStatus() {
  return useQuery({
    queryKey: ['audit-status'],
    queryFn: async () => unwrap(await api.GET('/api/audit/status')),
    refetchInterval: 60_000,
  })
}

/** Says so when who-did-what is not set up, or not current. */
export function AuditNotice() {
  const status = useAuditStatus()
  const { hasRole } = useAuth()
  const admin = hasRole('admin')
  if (!status.data) return null
  if (status.data.sources === 0) {
    return (
      <Alert
        type="info"
        showIcon
        title={t("Who did what needs the clusters' security audit logs.")}
        description={
          admin ? (
            tx('Connect them in {link}.', { link: <Link to="/admin/audit">{t('Admin → Audit logs')}</Link> })
          ) : (
            t('An admin connects them in Admin → Audit logs.')
          )
        }
      />
    )
  }
  if (status.data.problems.length > 0) {
    return (
      <Alert
        type="warning"
        showIcon
        title={t('An audit log cannot be read right now.')}
        description={
          <>
            {status.data.problems[0]} {admin && <Link to="/admin/audit">{t('Audit logs')}</Link>}
          </>
        }
      />
    )
  }
  return (
    <Typography.Text type="secondary" style={{ fontSize: 12 }}>{t('Newest audit event read {newest_event_at}.', { newest_event_at: ago(status.data.newest_event_at) })}</Typography.Text>
  )
}
