import { CodeOutlined, EditOutlined, ExportOutlined, HistoryOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Alert, Breadcrumb, Button, Card, Checkbox, Col, Flex, Row, Segmented, Skeleton, Tag, Typography } from 'antd'
import { useCallback, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { api, type Runbook, unwrap } from '../../api/client'
import { Markdown, type MarkdownOptions, outline } from '../../components/Markdown'
import { t } from '../../i18n'
import { ago } from '../../utils/format'
import { ExportModal } from './ExportModal'
import {
  filledCount,
  KindTag,
  PLATFORM_ORDER,
  platformLabel,
  RUNBOOK_LANGUAGE,
  runbookLanguage,
  titleDir,
  useArrays,
  useLibrary,
  useValues,
  useVariables,
  VariablesDrawer,
  VersionsDrawer,
} from './shared'
import { substitute } from './variables'

/** The sections ticked as done, kept in this browser for this version of the runbook. */
function useDone(key: string) {
  const [done, setDone] = useState<ReadonlySet<string>>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(key) ?? '[]') as unknown
      return new Set(Array.isArray(saved) ? saved.filter((s): s is string => typeof s === 'string') : [])
    } catch {
      return new Set()
    }
  })
  const save = useCallback(
    (next: Set<string>) => {
      setDone(next)
      try {
        if (next.size) localStorage.setItem(key, JSON.stringify([...next]))
        else localStorage.removeItem(key)
      } catch {
        // storage blocked: the ticks last until the page closes
      }
    },
    [key],
  )
  return {
    done,
    toggle: (id: string) => {
      const next = new Set(done)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      save(next)
    },
    clear: () => save(new Set()),
  }
}

/** The languages a runbook is written in, as their speakers write them. */
const LANGUAGE_NAMES: Record<string, string> = { en: 'English', he: 'עברית' }
/** The runbook's language: the one chosen last on a runbook, else the portal's, when it is written in it. */
function useRunbookLanguage(available: string[]) {
  const [wanted, setWanted] = useState<string>(runbookLanguage)
  const shown = available.includes(wanted) ? wanted : 'en'
  const choose = (next: string) => {
    setWanted(next)
    try {
      localStorage.setItem(RUNBOOK_LANGUAGE, next)
    } catch {
      // storage blocked: the choice lasts until the page closes
    }
  }
  return [shown, choose] as const
}

/** The runbook in one language: its title, topic and body (English is the runbook itself). */
export function inLanguage(runbook: Runbook, lang: string): Runbook {
  const other = runbook.languages?.[lang]
  const body = runbook.bodies?.[lang]
  if (lang === 'en' || !other || body === undefined) return runbook
  return { ...runbook, title: other.title, topic: other.topic ?? runbook.topic, body }
}

function Steps({ runbook, lang, dir }: { runbook: Runbook; lang: string; dir: 'rtl' | 'auto' }) {
  const headings = useMemo(() => {
    const all = outline(runbook.body)
    const top = Math.min(...all.map((h) => h.level))
    return all.filter((h) => h.level === top)
  }, [runbook.body])
  const { done, toggle, clear } = useDone(`esm.runbook.${runbook.slug}.v${runbook.version}${lang === 'en' ? '' : `.${lang}`}`)
  if (headings.length < 2) return null
  const count = headings.filter((h) => done.has(h.id)).length
  return (
    <Card
      size="small"
      title={runbook.kind === 'runbook' ? t('{done} of {total} steps done', { done: count, total: headings.length }) : t('Contents')}
      extra={
        count > 0 ? (
          <Button size="small" type="link" onClick={clear}>
            {t('Start over')}
          </Button>
        ) : undefined
      }
      className="esm-no-print"
      style={{ position: 'sticky', top: 16 }}
    >
      <Flex vertical gap={6}>
        {headings.map((h) => (
          <Flex key={h.id} gap={8} align="start">
            {runbook.kind === 'runbook' && <Checkbox checked={done.has(h.id)} onChange={() => toggle(h.id)} aria-label={h.text} />}
            <a
              href={`#${h.id}`}
              dir={dir}
              className={done.has(h.id) ? 'esm-md-done' : undefined}
              style={done.has(h.id) ? { textDecoration: 'line-through', opacity: 0.6 } : undefined}
              onClick={(event) => {
                event.preventDefault()
                document.getElementById(h.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
              }}
            >
              {h.text}
            </a>
          </Flex>
        ))}
      </Flex>
    </Card>
  )
}

/** One runbook: its steps, its commands with this environment's values, and the other platforms of its topic. */
export function RunbookPage() {
  const { slug = '' } = useParams()
  const navigate = useNavigate()
  const library = useLibrary()
  const variables = useVariables()
  const values = useValues()
  const arrays = useArrays()
  const [editing, setEditing] = useState(false)
  const [history, setHistory] = useState(false)
  const [exporting, setExporting] = useState(false)
  const runbook = useQuery({
    queryKey: ['runbook', slug],
    queryFn: async (): Promise<Runbook> => unwrap(await api.GET('/api/runbooks/{slug}', { params: { path: { slug } } })),
  })
  const available = ['en', ...Object.keys(runbook.data?.bodies ?? {})]
  const [lang, setLang] = useRunbookLanguage(available)
  const r = runbook.data ? inLanguage(runbook.data, lang) : undefined
  const options = useMemo<MarkdownOptions>(
    () => ({
      link: (href) => r?.links[href] ?? null,
      code: (text) => substitute(text, values, arrays),
    }),
    [r?.links, values, arrays],
  )

  if (runbook.isPending) return <Skeleton active />
  if (runbook.isError || !r) return <Alert type="error" showIcon title={runbook.error?.message ?? t('Runbook not found')} />
  const siblings = (library.data?.runbooks ?? [])
    .filter((other) => other.topic === r.topic)
    .sort((a, b) => PLATFORM_ORDER.indexOf(a.platform) - PLATFORM_ORDER.indexOf(b.platform) || a.path.localeCompare(b.path))
  // Two runbooks of one topic on the same platform (with scripts, by hand): their file names tell them apart
  const switchLabel = (s: (typeof siblings)[number]) =>
    siblings.filter((o) => o.platform === s.platform).length > 1
      ? `${platformLabel(s.platform)}: ${(s.path.split('/').pop() ?? s.slug).replace(/\.(md|markdown)$/i, '').replace(/^\d+[-_]/, '')}`
      : platformLabel(s.platform)
  const { filled, total } = filledCount(r.variables, variables.data)

  return (
    <Flex vertical gap={12}>
      <Breadcrumb className="esm-no-print" items={[{ title: <Link to="/runbooks">{t('Runbooks')}</Link> }, { title: <span dir={titleDir(r, lang)}>{r.topic}</span> }]} />
      <Flex justify="space-between" align="start" gap={12} wrap>
        <Flex vertical gap={6} style={{ minWidth: 0, flex: 1 }}>
          <Typography.Title level={3} style={{ margin: 0 }} dir={titleDir(r, lang)}>
            {r.title}
          </Typography.Title>
          <Flex gap={6} wrap align="center">
            <Tag color="blue">{platformLabel(r.platform)}</Tag>
            <KindTag kind={r.kind} />
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {t('Version {version}, imported {when} by {user}', { version: r.version, when: ago(r.imported_at), user: r.imported_by ?? '?' })}
            </Typography.Text>
            <Typography.Text type="secondary" code style={{ fontSize: 12 }}>
              {r.path}
            </Typography.Text>
          </Flex>
          {available.length > 1 && (
            <Segmented
              className="esm-no-print"
              aria-label={t('Language of the runbook')}
              value={lang}
              onChange={(value) => setLang(String(value))}
              options={available.map((code) => ({ value: code, label: LANGUAGE_NAMES[code] ?? code }))}
              style={{ alignSelf: 'start' }}
            />
          )}
          {siblings.length > 1 && (
            <Segmented
              className="esm-no-print"
              value={r.slug}
              onChange={(value) => navigate(`/runbooks/${String(value)}`)}
              options={siblings.map((s) => ({ value: s.slug, label: <span dir="auto">{switchLabel(s)}</span> }))}
              style={{ alignSelf: 'start' }}
            />
          )}
        </Flex>
        <Flex gap={8} wrap className="esm-no-print">
          {total > 0 && (
            <Button type={filled ? 'default' : 'primary'} icon={<EditOutlined />} onClick={() => setEditing(true)}>
              {t('Your values ({filled} of {total})', { filled, total })}
            </Button>
          )}
          <Button icon={<HistoryOutlined />} onClick={() => setHistory(true)}>
            {t('Versions')}
          </Button>
          <Button icon={<ExportOutlined />} onClick={() => setExporting(true)}>
            {t('Export')}
          </Button>
        </Flex>
      </Flex>
      {total > 0 && filled === 0 && (
        <Alert
          className="esm-no-print"
          type="info"
          showIcon
          title={t('Fill in your values once, and every command here shows them, ready to copy.')}
          action={
            <Button size="small" type="primary" onClick={() => setEditing(true)}>
              {t('Fill in')}
            </Button>
          }
        />
      )}
      {r.files.length > 0 && (
        <Flex gap={8} wrap align="center" className="esm-no-print">
          <Typography.Text type="secondary">{t('Files it uses:')}</Typography.Text>
          {r.files.map((f) => (
            <Link key={f.id} to={`/runbooks/files/${f.id}`}>
              <Tag icon={<CodeOutlined />}>{f.path.split('/').pop()}</Tag>
            </Link>
          ))}
        </Flex>
      )}
      <Row gutter={[16, 16]}>
        <Col xs={24} xl={6}>
          <Steps runbook={r} lang={lang} dir={titleDir(runbook.data ?? r, lang)} />
        </Col>
        <Col xs={24} xl={18}>
          <Card>
            <Markdown text={r.body} options={options} />
          </Card>
        </Col>
      </Row>
      <VariablesDrawer names={r.variables} open={editing} onClose={() => setEditing(false)} />
      <ExportModal runbook={r} open={exporting} onClose={() => setExporting(false)} />
      <VersionsDrawer
        open={history}
        onClose={() => setHistory(false)}
        title={r.title}
        current={r.version}
        markdown
        list={async () => unwrap(await api.GET('/api/runbooks/{slug}/versions', { params: { path: { slug } } }))}
        detail={async (version) => unwrap(await api.GET('/api/runbooks/{slug}/versions/{version}', { params: { path: { slug, version } } }))}
      />
    </Flex>
  )
}
