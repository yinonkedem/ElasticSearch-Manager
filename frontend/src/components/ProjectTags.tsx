import { LockOutlined } from '@ant-design/icons'
import { Tag, Tooltip, Typography } from 'antd'
import { Link } from 'react-router'
import { msg, t } from '../i18n'

const CRITICALITY: Record<string, string> = {
  low: msg('Low: an outage can wait for working hours'),
  medium: msg('Medium: needs attention the same day'),
  high: msg('High: affects production users'),
  critical: msg('Critical: the business stops without it'),
}

const CLASSIFICATION: Record<string, string> = {
  public: msg('Public data'),
  internal: msg('Internal: for employees only'),
  confidential: msg('Confidential: limited to the people who need it'),
  restricted: msg('Restricted: personal or regulated data'),
}

export function CriticalityTag({ value }: { value: string }) {
  return (
    <Tooltip title={CRITICALITY[value] ? t(CRITICALITY[value] ?? '') : undefined}>
      <Tag>{t('criticality: {value}', { value })}</Tag>
    </Tooltip>
  )
}

export function ClassificationTag({ value }: { value: string }) {
  return (
    <Tooltip title={CLASSIFICATION[value] ? t(CLASSIFICATION[value] ?? '') : undefined}>
      <Tag icon={value === 'restricted' || value === 'confidential' ? <LockOutlined /> : undefined}>{value}</Tag>
    </Tooltip>
  )
}

const SOURCE: Record<string, string> = {
  assigned: msg('assigned by an admin'),
  meta: msg('named in _meta'),
  rule: msg('by an ownership rule'),
}

/** The project owning an index pattern, and how that was decided. */
export function OwnerTag({
  projectId,
  project,
  source,
  detail,
  link = true,
}: {
  projectId: number | null | undefined
  project: string | null | undefined
  source?: string | null
  detail?: string | null
  link?: boolean
}) {
  if (!projectId || !project) return <Typography.Text type="secondary">{t('no owner')}</Typography.Text>
  const label = <Tag color="blue">{project}</Tag>
  return (
    <Tooltip title={detail ?? (source && SOURCE[source] ? t(SOURCE[source] ?? '') : undefined)}>
      {link ? <Link to={`/projects/${projectId}`}>{label}</Link> : label}
    </Tooltip>
  )
}
