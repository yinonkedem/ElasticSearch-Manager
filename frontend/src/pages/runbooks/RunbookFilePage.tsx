import { DownloadOutlined, EditOutlined, HistoryOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Alert, Breadcrumb, Button, Card, Col, Flex, Form, Input, Row, Segmented, Skeleton, Tag, Typography } from 'antd'
import { useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router'

import { api, type RunbookFile, unwrap } from '../../api/client'
import { CodeBlock } from '../../components/Markdown'
import { t } from '../../i18n'
import { ago } from '../../utils/format'
import { fileKindLabel, filledCount, platformLabel, useArrays, useValues, useVariables, VariablesDrawer, VersionsDrawer } from './shared'
import { download, joined, shellQuote, substitute } from './variables'

const RUNNERS: Record<string, string> = { bash: 'bash', python: 'python3', powershell: 'pwsh' }

/** The command that runs a script from its runbooks' folder: its variables, then the script and its arguments. */
function command(file: RunbookFile, args: string[], values: Record<string, string>): string {
  const lines: string[] = []
  if (file.folder) lines.push(`cd ${shellQuote(file.folder)}   # from the top of the repository`)
  for (const name of file.environment) lines.push(`export ${name}=${values[name] ? shellQuote(values[name]) : `<${name}>`}`)
  const runner = RUNNERS[file.language] ?? 'bash'
  const written = args.map((a, n) => (a.trim() ? shellQuote(a.trim()) : `<${file.arguments[n]?.name ?? n + 1}>`))
  lines.push([runner, file.relative, ...written].join(' '))
  return lines.join('\n')
}

function RunIt({ file, values }: { file: RunbookFile; values: Record<string, string> }) {
  const [args, setArgs] = useState<string[]>(() => file.arguments.map((a) => a.example))
  useEffect(() => setArgs(file.arguments.map((a) => a.example)), [file])
  const text = command(file, args, values)
  return (
    <Card size="small" title={t('Run it')}>
      <Flex vertical gap={12}>
        {file.arguments.length > 0 && (
          <Form layout="vertical">
            <Row gutter={12}>
              {file.arguments.map((a, n) => (
                <Col key={a.name} xs={24} md={12}>
                  <Form.Item label={<Typography.Text code>{a.name}</Typography.Text>} style={{ marginBottom: 8 }}>
                    <div dir="ltr">
                    <Input
                      value={args[n] ?? ''}
                      placeholder={a.example}
                      onChange={(event) => setArgs(args.map((v, i) => (i === n ? event.target.value : v)))}
                    />
                    </div>
                  </Form.Item>
                </Col>
              ))}
            </Row>
          </Form>
        )}
        <div className="esm-md">
          <CodeBlock lang="bash" text={text} />
        </div>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {t('The portal never runs scripts: copy the command to the server, in a copy of the repository.')}
        </Typography.Text>
      </Flex>
    </Card>
  )
}

/** A script, template or settings file of the runbooks: what it says about itself, how to run it, and its text
 * (templates: with this environment's values, ready to download). */
export function RunbookFilePage() {
  const { fileId = '' } = useParams()
  const id = Number(fileId)
  const values = useValues()
  const arrays = useArrays()
  const variables = useVariables()
  const [editing, setEditing] = useState(false)
  const [history, setHistory] = useState(false)
  const [filledIn, setFilledIn] = useState(true)
  const file = useQuery({
    queryKey: ['runbook-file', id],
    queryFn: async (): Promise<RunbookFile> => unwrap(await api.GET('/api/runbooks/files/{file_id}', { params: { path: { file_id: id } } })),
  })
  const f = file.data
  const fillable = f ? f.kind !== 'script' && f.variables.length > 0 : false
  const segments = useMemo(() => (f && fillable && filledIn ? substitute(f.content, values, arrays) : undefined), [f, fillable, filledIn, values, arrays])

  if (file.isPending) return <Skeleton active />
  if (file.isError || !f) return <Alert type="error" showIcon title={file.error?.message ?? t('File not found')} />
  const name = f.path.split('/').pop() ?? f.path
  const { filled, total } = filledCount(f.variables, variables.data)

  return (
    <Flex vertical gap={12}>
      <Breadcrumb
        items={[
          { title: <Link to="/runbooks">{t('Runbooks')}</Link> },
          { title: <Link to="/runbooks?tab=files">{t('Scripts and files')}</Link> },
          { title: name },
        ]}
      />
      <Flex justify="space-between" align="start" gap={12} wrap>
        <Flex vertical gap={6}>
          <Typography.Title level={3} style={{ margin: 0 }}>
            {name}
          </Typography.Title>
          <Flex gap={6} wrap align="center">
            <Tag color="blue">{fileKindLabel(f.kind)}</Tag>
            <Tag>{f.language}</Tag>
            <Typography.Text type="secondary" code style={{ fontSize: 12 }}>
              {f.path}
            </Typography.Text>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {t('Version {version}, imported {when}', { version: f.version, when: ago(f.imported_at) })}
            </Typography.Text>
          </Flex>
          {f.used_by.length > 0 && (
            <Flex gap={8} wrap align="center">
              <Typography.Text type="secondary">{t('Used in:')}</Typography.Text>
              {f.used_by.map((r) => (
                <Link key={r.slug} to={`/runbooks/${r.slug}`} dir="auto">
                  {r.topic} · {platformLabel(r.platform)}
                </Link>
              ))}
            </Flex>
          )}
        </Flex>
        <Flex gap={8} wrap>
          {total > 0 && (
            <Button icon={<EditOutlined />} onClick={() => setEditing(true)}>
              {t('Your values ({filled} of {total})', { filled, total })}
            </Button>
          )}
          <Button icon={<HistoryOutlined />} onClick={() => setHistory(true)}>
            {t('Versions')}
          </Button>
        </Flex>
      </Flex>

      {f.doc && (
        <Card size="small" title={t('What it does')}>
          <pre dir="ltr" style={{ margin: 0, whiteSpace: 'pre-wrap', fontFamily: 'inherit' }}>
            {f.doc}
          </pre>
        </Card>
      )}
      {f.kind === 'script' && <RunIt file={f} values={values} />}

      <div className="esm-md">
        <CodeBlock
          lang={f.language}
          text={f.content}
          segments={segments}
          actions={
            <>
              {fillable && (
                <Segmented
                  size="small"
                  value={filledIn ? 'filled' : 'git'}
                  onChange={(value) => setFilledIn(value === 'filled')}
                  options={[
                    { value: 'filled', label: t('With your values') },
                    { value: 'git', label: t('As in git') },
                  ]}
                />
              )}
              <Button
                size="small"
                type="text"
                icon={<DownloadOutlined />}
                onClick={() => download(f.kind === 'env' ? name.replace('.example', '') : name, segments ? joined(segments) : f.content)}
              >
                {t('Download')}
              </Button>
            </>
          }
        />
      </div>
      {fillable && filledIn && filled < total && (
        <Typography.Text type="secondary">
          {t('Variables without a value stay as written in git: envsubst or the shell fills them in.')}
        </Typography.Text>
      )}
      <VariablesDrawer names={f.variables} open={editing} onClose={() => setEditing(false)} />
      <VersionsDrawer
        open={history}
        onClose={() => setHistory(false)}
        title={name}
        current={f.version}
        markdown={false}
        lang={f.language}
        list={async () => unwrap(await api.GET('/api/runbooks/files/{file_id}/versions', { params: { path: { file_id: id } } }))}
        detail={async (version) => unwrap(await api.GET('/api/runbooks/files/{file_id}/versions/{version}', { params: { path: { file_id: id, version } } }))}
      />
    </Flex>
  )
}
