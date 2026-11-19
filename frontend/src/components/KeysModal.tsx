import { CopyOutlined } from '@ant-design/icons'
import { Alert, App, Button, Flex, Input, Modal, Typography } from 'antd'

import { t } from '../i18n'
import { dateTime } from '../utils/format'

export interface NewKey {
  name?: string | null
  id?: string | null
  encoded: string
  expiration?: number | null
}

export function copyText(text: string, done: () => void, fallback: () => void) {
  // The clipboard API needs HTTPS (or localhost); without it, select the text by hand.
  if (!navigator.clipboard) {
    fallback()
    return
  }
  navigator.clipboard.writeText(text).then(done, fallback)
}

/** API keys an apply made: shown here once, never stored by the portal. */
export function KeysModal({ keys, onClose }: { keys: NewKey[]; onClose: () => void }) {
  const { message } = App.useApp()
  return (
    <Modal
      open={keys.length > 0}
      title={t('New API keys: copy them now')}
      onCancel={onClose}
      footer={<Button type="primary" onClick={onClose}>{t('I copied them')}</Button>}
      closable={false}
      mask={{ closable: false }}
      width={720}
    >
      <Alert
        type="warning"
        showIcon
        title={t('Shown once. ES Manager does not keep them.')}
        description={t('Give each key to the team through a safe channel (a password manager or secret store), never by email or in a ticket.')}
        style={{ marginBottom: 12 }}
      />
      <Flex vertical gap={12}>
        {keys.map((key) => (
          <div key={key.id ?? key.name}>
            <Typography.Text strong>{key.name}</Typography.Text>
            <Typography.Text type="secondary" style={{ marginInlineStart: 8 }}>
              {key.expiration ? t('id {id}, valid until {date}', { id: key.id, date: dateTime(key.expiration) }) : t('id {id}', { id: key.id })}
            </Typography.Text>
            <Flex gap={8} style={{ marginTop: 4 }}>
              <Input readOnly value={key.encoded} style={{ fontFamily: 'monospace' }} aria-label={t('API key {name}', { name: key.name })} />
              <Button
                icon={<CopyOutlined />}
                onClick={() =>
                  copyText(key.encoded, () => void message.success(t('Key copied')), () => void message.info(t('Select the key and copy it')))
                }
              >{t('Copy')}</Button>
            </Flex>
          </div>
        ))}
      </Flex>
    </Modal>
  )
}
