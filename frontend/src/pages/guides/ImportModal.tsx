import { InboxOutlined } from '@ant-design/icons'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, Checkbox, Flex, Form, Input, Modal, Radio, Tag, Typography, Upload } from 'antd'
import { useState } from 'react'
import { Link } from 'react-router'

import { api, type GuideImportResult, unwrap } from '../../api/client'
import { t } from '../../i18n'
import { base64 } from './shared'

const MAX_MB = 50

interface Options {
  audience: 'everyone' | 'team'
  category?: string
  replace: boolean
}

/** Imports Markdown and text files, or .zip archives of them with their pictures (or another portal's export). */
export function ImportModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [files, setFiles] = useState<File[]>([])
  const [result, setResult] = useState<GuideImportResult | null>(null)
  const [form] = Form.useForm<Options>()
  const size = files.reduce((sum, file) => sum + file.size, 0)

  const upload = useMutation({
    mutationFn: async (options: Options) => {
      const encoded = await Promise.all(files.map(async (file) => ({ name: file.name, data: await base64(file) })))
      return unwrap(
        await api.POST('/api/guides/import', {
          body: { files: encoded, audience: options.audience, category: options.category?.trim() || null, replace: options.replace },
        }),
      )
    },
    onSuccess: (data) => {
      setResult(data)
      setFiles([])
      void queryClient.invalidateQueries({ queryKey: ['guides'] })
      void queryClient.invalidateQueries({ queryKey: ['guide-categories'] })
    },
  })

  const close = () => {
    setFiles([])
    setResult(null)
    upload.reset()
    form.resetFields()
    onClose()
  }

  return (
    <Modal
      open={open}
      title={t('Import guides')}
      okText={result ? t('Done') : t('Import')}
      okButtonProps={{ disabled: !result && (!files.length || size > MAX_MB * 1024 * 1024) }}
      confirmLoading={upload.isPending}
      onOk={() => (result ? close() : form.submit())}
      onCancel={close}
      width={640}
      destroyOnHidden
    >
      {result ? (
        <Flex vertical gap={12}>
          <Alert type="success" showIcon title={t('{count} guide(s) imported', { count: result.guides.length })} />
          {result.guides.map((guide) => (
            <Flex key={guide.slug} vertical gap={2}>
              <Flex gap={8} align="center" wrap>
                <Link to={`/guides/${guide.slug}`} onClick={close}>
                  {guide.title}
                </Link>
                <Tag>{guide.updated ? t('updated') : t('new')}</Tag>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {guide.source}
                </Typography.Text>
              </Flex>
              {guide.missing_images.length > 0 && (
                <Typography.Text type="warning" style={{ fontSize: 12 }}>
                  {t('Pictures not found in the files: {names}', { names: guide.missing_images.join(', ') })}
                </Typography.Text>
              )}
            </Flex>
          ))}
          {result.skipped.length > 0 && (
            <Typography.Text type="secondary">
              {t('Skipped (not Markdown, text or pictures): {names}', { names: result.skipped.join(', ') })}
            </Typography.Text>
          )}
        </Flex>
      ) : (
        <Form form={form} layout="vertical" initialValues={{ audience: 'team', replace: false }} onFinish={(options) => upload.mutate(options)}>
          <Upload.Dragger
            multiple
            accept=".docx,.md,.markdown,.txt,.zip"
            fileList={files.map((file, n) => ({ uid: `${n}-${file.name}`, name: file.name, size: file.size, status: 'done' as const }))}
            beforeUpload={(file) => {
              setFiles((current) => [...current, file])
              return false
            }}
            onRemove={(removed) => setFiles((current) => current.filter((file, n) => `${n}-${file.name}` !== removed.uid))}
          >
            <p className="ant-upload-drag-icon">
              <InboxOutlined />
            </p>
            <p>{t('Drop Word (.docx), Markdown (.md) or text (.txt) files here, or a .zip of a folder with its pictures')}</p>
            <Typography.Text type="secondary">
              {t("A Word document becomes a guide with its headings, steps, tables and pictures, and is kept for readers to download. The title is the document's title (or first heading). A folder in the .zip becomes the category; an export of another portal keeps everything.")}
            </Typography.Text>
          </Upload.Dragger>
          {size > MAX_MB * 1024 * 1024 && (
            <Alert type="error" showIcon title={t('Import at most {size} MB at once', { size: MAX_MB })} style={{ marginTop: 12 }} />
          )}
          <Form.Item label={t('Who reads them')} name="audience" style={{ marginTop: 16 }} extra={t('An export of another portal keeps its own choice.')}>
            <Radio.Group
              options={[
                { value: 'team', label: t('DBA team only (runbooks)') },
                { value: 'everyone', label: t('Everyone who signs in') },
              ]}
            />
          </Form.Item>
          <Form.Item label={t('Category')} name="category" extra={t('Empty: the folder in the .zip, if there is one.')}>
            <Input maxLength={80} placeholder={t('For example Runbooks')} />
          </Form.Item>
          <Form.Item name="replace" valuePropName="checked">
            <Checkbox>{t('Update guides that have the same short name (a new version), instead of adding copies')}</Checkbox>
          </Form.Item>
          {upload.isError && <Alert type="error" showIcon title={upload.error.message} />}
        </Form>
      )}
    </Modal>
  )
}
