import { InboxOutlined } from '@ant-design/icons'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, Flex, Modal, Table, Tag, Typography, Upload } from 'antd'
import { useState } from 'react'

import { api, type RunbookImport, type RunbookImportChange, unwrap } from '../../api/client'
import { msg, t } from '../../i18n'
import { base64 } from '../guides/shared'
import { fileKindLabel, KindTag, platformLabel } from './shared'

const MAX_MB = 50
const CHANGES: Record<string, [string, string]> = {
  new: [msg('new'), 'green'],
  changed: [msg('changed'), 'blue'],
  removed: [msg('removed'), 'red'],
  unchanged: [msg('unchanged'), 'default'],
}

function ChangeTag({ change }: { change: string }) {
  const [label, color] = CHANGES[change] ?? [change, 'default']
  return <Tag color={color}>{t(label)}</Tag>
}

const ORDER = ['new', 'changed', 'removed', 'unchanged']
const byChange = (a: RunbookImportChange, b: RunbookImportChange) => ORDER.indexOf(a.change) - ORDER.indexOf(b.change) || a.path.localeCompare(b.path)

/**
 * A .zip of the runbooks' repository (GitHub's "Download ZIP", or `git archive`): first what would change, then
 * applied. Runbooks that left the repository are kept as removed.
 */
export function ImportModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [file, setFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<RunbookImport | null>(null)

  const send = useMutation({
    mutationFn: async (dryRun: boolean) => {
      if (!file) throw new Error(t('Choose the .zip first'))
      return unwrap(await api.POST('/api/runbooks/import', { body: { name: file.name, data: await base64(file), dry_run: dryRun } }))
    },
    onSuccess: (data) => {
      setPreview(data)
      if (data.applied) {
        void queryClient.invalidateQueries({ queryKey: ['runbooks'] })
        void queryClient.invalidateQueries({ queryKey: ['runbook'] })
        void queryClient.invalidateQueries({ queryKey: ['runbook-file'] })
        void queryClient.invalidateQueries({ queryKey: ['runbook-variables'] })
      }
    },
  })

  const close = () => {
    setFile(null)
    setPreview(null)
    send.reset()
    onClose()
  }
  const changes = preview ? [...preview.runbooks, ...preview.files].filter((c) => c.change !== 'unchanged').length : 0
  const tooBig = !!file && file.size > MAX_MB * 1024 * 1024

  return (
    <Modal
      open={open}
      width={900}
      title={t('Import runbooks from git')}
      okText={preview?.applied ? t('Done') : preview ? t('Apply {count} changes', { count: changes }) : t('Check')}
      okButtonProps={{ disabled: !file || tooBig || (!!preview && !preview.applied && changes === 0) }}
      confirmLoading={send.isPending}
      onOk={() => (preview?.applied ? close() : send.mutate(!preview))}
      onCancel={close}
    >
      <Flex vertical gap={12}>
        {!preview && (
          <>
            <Typography.Paragraph style={{ margin: 0 }}>
              {t('Download the repository as a .zip (on GitHub: Code → Download ZIP), carry it in, and choose it here. The portal shows what would change before anything is kept.')}
            </Typography.Paragraph>
            <Upload.Dragger
              accept=".zip"
              maxCount={1}
              beforeUpload={(chosen) => {
                setFile(chosen)
                return false
              }}
              onRemove={() => setFile(null)}
              fileList={file ? [{ uid: '1', name: file.name, size: file.size, status: 'done' }] : []}
            >
              <p className="ant-upload-drag-icon">
                <InboxOutlined />
              </p>
              <p className="ant-upload-text">{t('Choose or drop the .zip')}</p>
              <p className="ant-upload-hint">{t('Up to {size} MB. Runbooks are Markdown files that start with a topic: header.', { size: MAX_MB })}</p>
            </Upload.Dragger>
            {tooBig && <Alert type="error" showIcon title={t('Larger than {size} MB', { size: MAX_MB })} />}
          </>
        )}
        {send.isError && <Alert type="error" showIcon title={send.error.message} />}
        {preview && (
          <>
            <Alert
              type={preview.applied ? 'success' : changes ? 'info' : 'success'}
              showIcon
              title={
                preview.applied
                  ? t('Imported: {count} changes', { count: changes })
                  : changes
                    ? t('{count} changes from {file}. Nothing is kept until you apply them.', { count: changes, file: file?.name ?? '' })
                    : t('Everything is up to date: nothing to change')
              }
            />
            <Typography.Title level={5} style={{ margin: 0 }}>
              {t('Runbooks')}
            </Typography.Title>
            <Table<RunbookImportChange>
              rowKey="path"
              size="small"
              pagination={{ pageSize: 10, hideOnSinglePage: true }}
              dataSource={[...preview.runbooks].sort(byChange)}
              columns={[
                { title: t('Change'), dataIndex: 'change', width: 110, render: (change: string) => <ChangeTag change={change} /> },
                { title: t('Topic'), dataIndex: 'topic', render: (topic: string, c) => (<Flex gap={4} wrap>{topic}<KindTag kind={c.kind} /></Flex>) },
                { title: t('Platform'), dataIndex: 'platform', width: 140, render: (p: string) => platformLabel(p) },
                { title: t('Title'), dataIndex: 'title', render: (title: string, c) => (<Flex vertical><span dir="auto">{title}</span><Typography.Text type="secondary" style={{ fontSize: 12 }} code>{c.path}</Typography.Text></Flex>) },
              ]}
            />
            {preview.files.length > 0 && (
              <>
                <Typography.Title level={5} style={{ margin: 0 }}>
                  {t('Scripts and files')}
                </Typography.Title>
                <Table<RunbookImportChange>
                  rowKey="path"
                  size="small"
                  pagination={{ pageSize: 10, hideOnSinglePage: true }}
                  dataSource={[...preview.files].sort(byChange)}
                  columns={[
                    { title: t('Change'), dataIndex: 'change', width: 110, render: (change: string) => <ChangeTag change={change} /> },
                    { title: t('File'), dataIndex: 'path', render: (path: string) => <Typography.Text code>{path}</Typography.Text> },
                    { title: t('Kind'), dataIndex: 'kind', width: 140, render: (kind: string) => fileKindLabel(kind) },
                  ]}
                />
              </>
            )}
            {preview.skipped.length > 0 && (
              <Alert
                type="warning"
                showIcon
                title={t('{count} files next to the runbooks are not shown in the portal', { count: preview.skipped.length })}
                description={
                  <ul style={{ margin: 0, paddingInlineStart: 20 }}>
                    {preview.skipped.map((s) => (
                      <li key={s.path}>
                        <Typography.Text code>{s.path}</Typography.Text>: {s.reason}
                      </li>
                    ))}
                  </ul>
                }
              />
            )}
          </>
        )}
      </Flex>
    </Modal>
  )
}
