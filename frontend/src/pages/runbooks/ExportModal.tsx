import { FileMarkdownOutlined, FilePdfOutlined } from '@ant-design/icons'
import { Alert, Checkbox, Flex, Modal, Radio, Typography } from 'antd'
import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'

import { api, type Runbook, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { CodeBlock, Markdown } from '../../components/Markdown'
import { t } from '../../i18n'
import { usePortal } from '../../portal'
import { dateTime } from '../../utils/format'
import { type ExportedFile, fileName, fillCodeBlocks, runbookMarkdown } from './exporting'
import { kindLabel, platformLabel, useArrays, useValues } from './shared'
import { download, substitute } from './variables'

interface Printed {
  filled: boolean
  files: (ExportedFile & { kind: string })[]
  about: [string, string][]
}

/** What the export says about the runbook: where it comes from, which values its commands show, who took it. */
function useAbout(r: Runbook) {
  const portal = usePortal().data
  const { user } = useAuth()
  return (filled: boolean): [string, string][] => [
    [t('Topic'), r.topic],
    [t('Platform'), platformLabel(r.platform)],
    [t('Kind'), kindLabel(r.kind)],
    [t('Version'), t('{version}, imported {when} by {user}', { version: r.version, when: dateTime(r.imported_at), user: r.imported_by ?? '?' })],
    [t('In git'), r.path],
    [
      t('Commands'),
      filled ? (portal?.name ? t('with the values of {environment}', { environment: portal.name }) : t('with the values of this portal')) : t('as written in git'),
    ],
    [t('Exported'), `${dateTime(new Date().toISOString())}${user?.username ? ` · ${user.username}` : ''}`],
  ]
}

/** The runbook laid out for paper: shown only while printing, in place of the whole page. */
function PrintDocument({ r, printed }: { r: Runbook; printed: Printed }) {
  const values = useValues()
  const arrays = useArrays()
  return createPortal(
    <div className="esm-print-doc">
      <h1 dir="auto">{r.title}</h1>
      <div className="esm-print-cover">
        <table className="esm-print-about">
          <tbody>
            {printed.about.map(([label, value]) => (
              <tr key={label}>
                <th>{label}</th>
                <td dir="auto">{value}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Markdown text={r.body} options={{ link: (href) => r.links[href] ?? null, code: printed.filled ? (text) => substitute(text, values, arrays) : undefined }} />
      {printed.files.length > 0 && (
        <div className="esm-md esm-print-files" dir="ltr">
          <h2>{t('Scripts and files')}</h2>
          {printed.files.map((f) => (
            <section key={f.relative}>
              <h3>{f.relative}</h3>
              {f.summary && <p>{f.summary}</p>}
              <CodeBlock
                lang={f.language}
                text={f.content}
                segments={printed.filled && f.kind !== 'script' ? substitute(f.content, values, arrays) : undefined}
              />
            </section>
          ))}
        </div>
      )}
    </div>,
    document.body,
  )
}

/** Export a runbook: a PDF (the browser's Save as PDF, so nothing is installed on the server) or one Markdown
 * file; with this environment's values or as in git; with the scripts and files it uses, in full. */
export function ExportModal({ runbook: r, open, onClose }: { runbook: Runbook; open: boolean; onClose: () => void }) {
  const values = useValues()
  const arrays = useArrays()
  const about = useAbout(r)
  const [format, setFormat] = useState<'pdf' | 'md'>('pdf')
  const [filled, setFilled] = useState(true)
  const [withFiles, setWithFiles] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [printed, setPrinted] = useState<Printed | null>(null)

  // Print once the document is on the page, then put everything back.
  useEffect(() => {
    if (!printed) return
    const title = document.title
    document.title = fileName(r.title, 'pdf').replace(/\.pdf$/, '') // the browser names the PDF after the title
    document.body.classList.add('esm-printing')
    const done = () => {
      document.body.classList.remove('esm-printing')
      document.title = title
      setPrinted(null)
    }
    window.addEventListener('afterprint', done, { once: true })
    const timer = window.setTimeout(() => window.print(), 300)
    return () => {
      window.clearTimeout(timer)
      window.removeEventListener('afterprint', done)
      document.body.classList.remove('esm-printing')
      document.title = title
    }
  }, [printed, r.title])

  const files = async (): Promise<(ExportedFile & { kind: string })[]> => {
    if (!withFiles) return []
    const all = await Promise.all(r.files.map(async (f) => unwrap(await api.GET('/api/runbooks/files/{file_id}', { params: { path: { file_id: f.id } } }))))
    return all.map((f) => ({ relative: f.relative, language: f.language, summary: f.summary, content: f.content, kind: f.kind }))
  }

  const run = async () => {
    setBusy(true)
    setError(null)
    try {
      const taken = await files()
      if (format === 'md') {
        const text = runbookMarkdown({
          title: r.title,
          about: about(filled),
          body: filled ? fillCodeBlocks(r.body, values, arrays) : r.body,
          files: taken.map((f) => (filled && f.kind !== 'script' ? { ...f, content: substitute(f.content, values, arrays).map((s) => s.text).join('') } : f)),
          filesHeading: t('Scripts and files'),
        })
        download(fileName(r.title, 'md'), text)
      } else {
        setPrinted({ filled, files: taken, about: about(filled) })
      }
      onClose()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Modal
        open={open}
        title={t('Export the runbook')}
        okText={format === 'pdf' ? t('Make the PDF') : t('Download')}
        cancelText={t('Cancel')}
        confirmLoading={busy}
        onOk={() => void run()}
        onCancel={onClose}
      >
        <Flex vertical gap={16}>
          {error && <Alert type="error" showIcon title={error} />}
          <Flex vertical gap={6}>
            <Typography.Text strong>{t('Format')}</Typography.Text>
            <Radio.Group value={format} onChange={(event) => setFormat(event.target.value as 'pdf' | 'md')}>
              <Flex vertical gap={6}>
                <Radio value="pdf">
                  <FilePdfOutlined /> {t('PDF')}
                  <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block' }}>
                    {t('The print window opens: choose Save as PDF as the printer.')}
                  </Typography.Text>
                </Radio>
                <Radio value="md">
                  <FileMarkdownOutlined /> {t('Markdown (.md)')}
                  <Typography.Text type="secondary" style={{ fontSize: 12, display: 'block' }}>
                    {t('One text file, for an editor, a wiki or git.')}
                  </Typography.Text>
                </Radio>
              </Flex>
            </Radio.Group>
          </Flex>
          <Flex vertical gap={6}>
            <Typography.Text strong>{t('Commands')}</Typography.Text>
            <Radio.Group value={filled} onChange={(event) => setFilled(event.target.value as boolean)}>
              <Flex vertical gap={6}>
                <Radio value={true}>{t('With your values')}</Radio>
                <Radio value={false}>{t('As in git')}</Radio>
              </Flex>
            </Radio.Group>
            {filled && (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {t('Passwords are never in it: the portal does not keep them.')}
              </Typography.Text>
            )}
          </Flex>
          <Checkbox checked={withFiles && r.files.length > 0} disabled={!r.files.length} onChange={(event) => setWithFiles(event.target.checked)}>
            {t('Add the {count} scripts and files it uses, in full', { count: r.files.length })}
          </Checkbox>
        </Flex>
      </Modal>
      {printed && <PrintDocument r={r} printed={printed} />}
    </>
  )
}
