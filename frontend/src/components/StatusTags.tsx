import {
  CheckCircleFilled,
  CloseCircleFilled,
  DisconnectOutlined,
  ExclamationCircleFilled,
  InfoCircleOutlined,
  KeyOutlined,
  QuestionCircleOutlined,
  SyncOutlined,
  WarningFilled,
} from '@ant-design/icons'
import { Tag, Tooltip } from 'antd'

/** Cluster health. State is never shown by color alone: every tag carries an icon and a word. */
export function HealthTag({ health }: { health: string | null | undefined }) {
  if (health === 'green')
    return (
      <Tag color="success" icon={<CheckCircleFilled />}>
        green
      </Tag>
    )
  if (health === 'yellow')
    return (
      <Tag color="warning" icon={<WarningFilled />}>
        yellow
      </Tag>
    )
  if (health === 'red')
    return (
      <Tag color="error" icon={<CloseCircleFilled />}>
        red
      </Tag>
    )
  return <Tag icon={<QuestionCircleOutlined />}>unknown</Tag>
}

/** Whether ES Manager can collect the cluster right now. Hidden when everything is fine. */
export function CollectionTag({ status, message }: { status: string; message?: string | null }) {
  const tag = {
    pending: (
      <Tag icon={<SyncOutlined spin />} color="processing">
        waiting for first collection
      </Tag>
    ),
    unreachable: (
      <Tag icon={<DisconnectOutlined />} color="error">
        unreachable
      </Tag>
    ),
    auth_failed: (
      <Tag icon={<KeyOutlined />} color="error">
        credentials rejected
      </Tag>
    ),
    error: (
      <Tag icon={<ExclamationCircleFilled />} color="warning">
        collection error
      </Tag>
    ),
  }[status]
  if (!tag) return null
  return message ? <Tooltip title={message}>{tag}</Tooltip> : tag
}

export function SeverityTag({ severity }: { severity: string }) {
  if (severity === 'critical')
    return (
      <Tag color="error" icon={<CloseCircleFilled />}>
        critical
      </Tag>
    )
  if (severity === 'warning')
    return (
      <Tag color="warning" icon={<WarningFilled />}>
        warning
      </Tag>
    )
  return <Tag icon={<InfoCircleOutlined />}>info</Tag>
}
