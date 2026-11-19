import { Alert, Button, Checkbox, Form, Input, Modal, Typography } from 'antd'
import { useEffect, useState } from 'react'

import { type ApplyAccount, forgetAccount, KEEP_MINUTES, keptAccount } from '../auth/applyAccount'
import { t } from '../i18n'
import { dateTime } from '../utils/format'

export interface ApplyChoice {
  account: ApplyAccount
  keep: boolean // keep it in this tab for 30 minutes once the apply worked
}

interface Props {
  open: boolean
  clusterId: number
  title: string
  description: string
  okText?: string
  loading: boolean
  error?: string | null
  onApply: (choice: ApplyChoice) => void
  onCancel: () => void
}

/**
 * Asks for the Elasticsearch account an apply uses, or offers the one kept in this tab for this cluster. The
 * server uses it for that one call and never stores it.
 */
export function ApplyAccountModal({ open, clusterId, title, description, okText, loading, error, onApply, onCancel }: Props) {
  const [form] = Form.useForm<ApplyAccount & { keep: boolean }>()
  const [kept, setKept] = useState(() => keptAccount(clusterId))
  useEffect(() => {
    if (open) setKept(keptAccount(clusterId))
  }, [open, clusterId])

  const close = () => {
    form.resetFields()
    onCancel()
  }
  const submit = () => {
    const current = keptAccount(clusterId)
    if (current) onApply({ account: current.account, keep: false })
    else form.submit()
  }

  return (
    <Modal open={open} title={title} okText={okText ?? t('Apply')} confirmLoading={loading} onOk={submit} onCancel={close} destroyOnHidden>
      <Typography.Paragraph>{description}</Typography.Paragraph>
      {error && <Alert type="error" showIcon title={error} style={{ marginBottom: 12 }} />}
      {kept ? (
        <Alert
          type="info"
          showIcon
          title={t('Applies with {user}, kept in this tab until {time}.', { user: kept.account.username, time: dateTime(kept.until) })}
          action={
            <Button
              size="small"
              onClick={() => {
                forgetAccount(clusterId)
                setKept(null)
              }}
            >
              {t('Use another account')}
            </Button>
          }
        />
      ) : (
        <Form
          form={form}
          layout="vertical"
          initialValues={{ keep: true }}
          onFinish={({ username, password, keep }) => onApply({ account: { username, password }, keep })}
        >
          <Form.Item label={t('User name')} name="username" rules={[{ required: true, message: t('Enter the user name') }]}>
            <Input autoComplete="off" />
          </Form.Item>
          <Form.Item label={t('Password')} name="password" rules={[{ required: true, message: t('Enter the password') }]}>
            <Input.Password autoComplete="new-password" />
          </Form.Item>
          <Form.Item name="keep" valuePropName="checked" extra={t('Only in this browser tab, never on the server. Reloading the page or signing out forgets it.')}>
            <Checkbox>{t('Keep it in this tab for {minutes} minutes', { minutes: KEEP_MINUTES })}</Checkbox>
          </Form.Item>
        </Form>
      )}
    </Modal>
  )
}
