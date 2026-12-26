import { DownloadOutlined, LockOutlined, SaveOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Drawer, Empty, Flex, Form, Input, Modal, Skeleton, Table, Tag, Tooltip, Typography } from 'antd'
import { Fragment, useEffect, useMemo, useState } from 'react'

import { api, type RunbookBuiltin, type RunbookLibrary, type RunbookSummary, type RunbookVariable, type RunbookVersion, type RunbookVersionDetail, unwrap } from '../../api/client'
import { CodeBlock, Markdown } from '../../components/Markdown'
import { language, msg, t } from '../../i18n'
import { usePortal } from '../../portal'
import { ago, dateTime } from '../../utils/format'
import { download, envFile } from './variables'

const PLATFORMS: Record<string, string> = {
  kubernetes: msg('On Kubernetes'),
  vms: msg('On VMs'),
  any: msg('Any platform'),
}
const KINDS: Record<string, string> = {
  runbook: msg('Runbook'),
  explainer: msg('Explainer'),
  reference: msg('Reference'),
  troubleshooting: msg('Troubleshooting'),
}
const FILE_KINDS: Record<string, string> = {
  script: msg('Script'),
  template: msg('Template file'),
  env: msg('Variables file'),
  config: msg('Settings file'),
}

/** Where the language chosen on a runbook is kept (this browser): the list shows runbooks in it too. */
export const RUNBOOK_LANGUAGE = 'esm.runbook.language'

/** The language to show runbooks in: the one chosen last on a runbook, else the portal's. */
export function runbookLanguage(): string {
  try {
    return localStorage.getItem(RUNBOOK_LANGUAGE) ?? language()
  } catch {
    return language()
  }
}

/** A runbook's title and topic in this language, when it is written in it (else in English). */
export function titleIn(r: RunbookSummary, lang: string): string {
  return r.languages?.[lang]?.title ?? r.title
}
export function topicIn(r: RunbookSummary, lang: string): string {
  return r.languages?.[lang]?.topic ?? r.topic
}

/** The direction of a runbook's title in this language: Hebrew reads right to left, even when it starts with
 * an English word ("Runbook לשדרוג..."), which would make the browser's own guess left to right. */
export function titleDir(r: RunbookSummary, lang: string): 'rtl' | 'auto' {
  return lang === 'he' && r.languages?.he ? 'rtl' : 'auto'
}

export const platformLabel = (platform: string) => t(PLATFORMS[platform] ?? platform)
export const kindLabel = (kind: string) => t(KINDS[kind] ?? kind)
export const fileKindLabel = (kind: string) => t(FILE_KINDS[kind] ?? kind)
export const PLATFORM_ORDER = ['kubernetes', 'vms', 'any']

export function KindTag({ kind }: { kind: string }) {
  if (kind === 'runbook') return null
  return <Tag color={kind === 'explainer' ? 'purple' : 'default'}>{kindLabel(kind)}</Tag>
}

export function useLibrary() {
  return useQuery({
    queryKey: ['runbooks'],
    queryFn: async (): Promise<RunbookLibrary> => unwrap(await api.GET('/api/runbooks')),
  })
}

/** The runbooks that come with this ES Manager, and how many of them this portal does not have yet. */
export function useBuiltin() {
  return useQuery({
    queryKey: ['runbooks', 'builtin'],
    queryFn: async (): Promise<RunbookBuiltin> => unwrap(await api.GET('/api/runbooks/builtin')),
  })
}

export function useVariables() {
  return useQuery({
    queryKey: ['runbook-variables'],
    queryFn: async (): Promise<RunbookVariable[]> => unwrap(await api.GET('/api/runbooks/variables')),
  })
}

/** The values filled in, by name (the empty ones are left out, so their commands stay as written). */
export function useValues(): Record<string, string> {
  const variables = useVariables().data
  return useMemo(() => {
    const out: Record<string, string> = {}
    for (const v of variables ?? []) if (v.value) out[v.name] = v.value
    return out
  }, [variables])
}

/** The variables that are bash arrays (their value is the words, space-separated). */
export function useArrays(): ReadonlySet<string> {
  const variables = useVariables().data
  return useMemo(() => new Set((variables ?? []).filter((v) => v.array).map((v) => v.name)), [variables])
}

/** Downloads env.sh with every variable of the runbooks and the values filled in here. */
export function useEnvDownload() {
  const variables = useVariables().data ?? []
  const portal = usePortal().data
  return () =>
    download(
      'env.sh',
      envFile(variables, `Variables of the runbooks${portal?.name ? `, ${portal.name}` : ''} (ES Manager, ${new Date().toISOString().slice(0, 10)})`),
    )
}

/** The form of the runbooks' variables: all of them, or the ones a runbook or file uses (`names`). */
export function VariablesForm({ names, onSaved }: { names?: readonly string[]; onSaved?: () => void }) {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const variables = useVariables()
  const envDownload = useEnvDownload()
  const [draft, setDraft] = useState<Record<string, string>>({})
  const shown = useMemo(() => {
    const all = variables.data ?? []
    if (!names) return all
    const order = new Map(names.map((name, n) => [name, n]))
    return all.filter((v) => order.has(v.name)).sort((a, b) => (order.get(a.name) ?? 0) - (order.get(b.name) ?? 0))
  }, [variables.data, names])
  useEffect(() => {
    setDraft(Object.fromEntries((variables.data ?? []).map((v) => [v.name, v.value ?? ''])))
  }, [variables.data])
  const changed = shown.filter((v) => !v.secret && !v.computed && (draft[v.name] ?? '') !== (v.value ?? ''))
  const save = useMutation({
    mutationFn: async () =>
      unwrap(await api.PUT('/api/runbooks/variables', { body: { values: Object.fromEntries(changed.map((v) => [v.name, draft[v.name] ?? ''])) } })),
    onSuccess: (data) => {
      queryClient.setQueryData(['runbook-variables'], data)
      void message.success(t('Saved: the commands show your values'))
      onSaved?.()
    },
  })

  if (variables.isPending) return <Skeleton active />
  if (variables.isError) return <Alert type="error" showIcon title={variables.error.message} />
  if (!shown.length) return <Empty description={t('No variables')} />
  const groups: [string, RunbookVariable[]][] = []
  for (const v of shown) {
    const last = groups[groups.length - 1]
    if (names || !last || last[0] !== v.group) groups.push([names ? '' : v.group, [v]])
    else last[1].push(v)
  }
  const merged = names ? [['', shown] as [string, RunbookVariable[]]] : groups

  return (
    <Flex vertical gap={12}>
      <Typography.Paragraph type="secondary" style={{ margin: 0 }}>
        {t('The values of this environment: every command in the runbooks shows them. Empty ones stay as written in git. Passwords are never kept.')}
      </Typography.Paragraph>
      {save.isError && <Alert type="error" showIcon title={save.error.message} />}
      <Form layout="vertical" onFinish={() => save.mutate()}>
        {merged.map(([group, items]) => (
          <Fragment key={group || 'all'}>
            {group && (
              <Typography.Title level={5} style={{ marginTop: 8 }}>
                {group}
              </Typography.Title>
            )}
            {items.map((v) => (
              <Form.Item
                key={v.name}
                style={{ marginBottom: 12 }}
                label={
                  <Flex gap={8} align="baseline" wrap>
                    <Typography.Text code>{v.name}</Typography.Text>
                    {v.array && <Tag>{t('list, separated by spaces')}</Tag>}
                    {v.comment && (
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        {v.comment}
                      </Typography.Text>
                    )}
                  </Flex>
                }
                extra={v.value && v.updated_by ? t('Set {when} by {user}', { when: ago(v.updated_at), user: v.updated_by }) : undefined}
              >
                <div dir="ltr">
                {v.computed ? (
                  <Tooltip title={t('Worked out on the server when the line runs: nothing to fill in')}>
                    <Input value={v.example} disabled />
                  </Tooltip>
                ) : v.secret ? (
                  <Input disabled prefix={<LockOutlined />} placeholder={t('A password: type it in the shell, the portal never keeps it')} />
                ) : (
                  <Input
                    value={draft[v.name] ?? ''}
                    placeholder={v.example}
                    title={v.array ? t('A list: the values separated by spaces') : undefined}
                    allowClear
                    onChange={(event) => setDraft({ ...draft, [v.name]: event.target.value })}
                  />
                )}
                </div>
              </Form.Item>
            ))}
          </Fragment>
        ))}
        <Flex gap={8} wrap>
          <Button type="primary" htmlType="submit" icon={<SaveOutlined />} disabled={!changed.length} loading={save.isPending}>
            {changed.length ? t('Save {count} values', { count: changed.length }) : t('Save')}
          </Button>
          <Button icon={<DownloadOutlined />} onClick={envDownload}>
            {t('Download env.sh')}
          </Button>
        </Flex>
      </Form>
    </Flex>
  )
}

export function VariablesDrawer({ names, open, onClose }: { names: readonly string[]; open: boolean; onClose: () => void }) {
  return (
    <Drawer open={open} onClose={onClose} title={t('Your values')} size="large">
      <VariablesForm names={names} onSaved={onClose} />
    </Drawer>
  )
}

/** "4 of 9 filled in", for a list of variable names. */
export function filledCount(names: readonly string[], variables: readonly RunbookVariable[] | undefined) {
  const byName = new Map((variables ?? []).map((v) => [v.name, v]))
  const fillable = names.filter((name) => {
    const v = byName.get(name)
    return v && !v.secret && !v.computed
  })
  return { filled: fillable.filter((name) => byName.get(name)?.value).length, total: fillable.length }
}

/** The imported versions of a runbook or file, each one readable. */
export function VersionsDrawer({
  open,
  onClose,
  title,
  current,
  list,
  detail,
  markdown,
  lang,
}: {
  open: boolean
  onClose: () => void
  title: string
  current: number
  list: () => Promise<RunbookVersion[]>
  detail: (version: number) => Promise<RunbookVersionDetail>
  markdown: boolean
  lang?: string
}) {
  const [shown, setShown] = useState<number | null>(null)
  const versions = useQuery({ queryKey: ['runbook-versions', title], enabled: open, queryFn: list })
  const one = useQuery({ queryKey: ['runbook-version', title, shown], enabled: shown !== null, queryFn: () => detail(shown ?? 0) })
  return (
    <Drawer open={open} onClose={onClose} title={t('Versions of {title}', { title })} size="large">
      {versions.isError && <Alert type="error" showIcon title={versions.error.message} />}
      <Table<RunbookVersion>
        rowKey="version"
        size="small"
        loading={versions.isPending}
        dataSource={versions.data}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        columns={[
          { title: t('Version'), dataIndex: 'version', width: 80 },
          { title: t('Imported'), key: 'saved', render: (_, v) => `${dateTime(v.saved_at)}${v.saved_by ? ` · ${v.saved_by}` : ''}` },
          {
            title: '',
            key: 'open',
            render: (_, v) =>
              v.version === current ? (
                <Tag>{t('current')}</Tag>
              ) : (
                <Button size="small" onClick={() => setShown(v.version)}>
                  {t('View')}
                </Button>
              ),
          },
        ]}
      />
      <Modal open={shown !== null} title={t('Version {version}', { version: shown })} width={960} footer={null} onCancel={() => setShown(null)}>
        {one.isPending ? (
          <Skeleton active />
        ) : one.data ? (
          markdown ? (
            <Markdown text={one.data.content} />
          ) : (
            <div className="esm-md">
              <CodeBlock lang={lang ?? ''} text={one.data.content} />
            </div>
          )
        ) : null}
      </Modal>
    </Drawer>
  )
}
