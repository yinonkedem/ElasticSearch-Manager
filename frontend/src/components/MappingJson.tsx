import { useQuery } from '@tanstack/react-query'
import { Alert, App, Button, Modal, Skeleton, Typography } from 'antd'

import { api, type MappingBody, unwrap } from '../api/client'
import { t } from '../i18n'

/** The full JSON of a stored mapping, read-only, with a copy button. */
export function MappingJson({ hash, title, onClose }: { hash: string | null; title: string; onClose: () => void }) {
  const { message } = App.useApp()
  const mapping = useQuery({
    queryKey: ['mapping', hash],
    enabled: hash !== null,
    staleTime: Infinity, // content-addressed: a hash never changes
    queryFn: async (): Promise<MappingBody> =>
      unwrap(await api.GET('/api/catalog/mappings/{digest}', { params: { path: { digest: hash ?? '' } } })),
  })
  const text = mapping.data ? JSON.stringify({ mappings: mapping.data.body }, null, 2) : ''

  const copy = () => {
    // The clipboard API needs HTTPS (or localhost); without it, select the text by hand.
    navigator.clipboard?.writeText(text).then(
      () => void message.success(t('Mapping copied')),
      () => void message.info(t('Select the text and copy it')),
    )
  }

  return (
    <Modal
      open={hash !== null}
      onCancel={onClose}
      title={title}
      width={760}
      footer={[
        <Button key="copy" onClick={copy} disabled={!text}>{t('Copy')}</Button>,
        <Button key="close" type="primary" onClick={onClose}>{t('Close')}</Button>,
      ]}
    >
      {mapping.isError && <Alert type="error" showIcon title={mapping.error.message} />}
      {mapping.isPending ? (
        <Skeleton active />
      ) : (
        <>
          <Typography.Text type="secondary">{t('{field_count} fields', { field_count: mapping.data?.field_count })}</Typography.Text>
          <pre style={{ maxHeight: '60vh', overflow: 'auto', fontSize: 12, margin: '8px 0 0' }}>{text}</pre>
        </>
      )}
    </Modal>
  )
}
