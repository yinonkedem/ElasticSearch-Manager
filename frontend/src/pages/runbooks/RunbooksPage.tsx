import { CodeOutlined, FileTextOutlined, ImportOutlined, SearchOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Col, Empty, Flex, Input, Row, Segmented, Skeleton, Table, Tabs, Tag, Typography } from 'antd'
import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import type { RunbookFileSummary, RunbookLibrary, RunbookSummary } from '../../api/client'
import { t } from '../../i18n'
import { ago, date } from '../../utils/format'
import { ImportModal, type ImportSource } from './ImportModal'
import { fileKindLabel, KindTag, PLATFORM_ORDER, platformLabel, runbookLanguage, titleDir, titleIn, topicIn, useBuiltin, useLibrary, VariablesForm } from './shared'

const HEADER = `---
topic: Filebeat          # runbooks with the same topic are grouped together
platform: vms            # vms or kubernetes
kind: runbook            # runbook (steps), explainer, reference, or troubleshooting
order: 6                 # place in the list (optional)
---

# Install Filebeat on the RHEL servers`

interface Topic {
  name: string
  dir: 'rtl' | 'auto'
  order: number
  runbooks: RunbookSummary[]
}

/** The runbooks by topic (its English name groups them; it shows in the runbooks' language when they have one). */
function topicsOf(runbooks: RunbookSummary[], lang = runbookLanguage()): Topic[] {
  const topics = new Map<string, Topic>()
  for (const r of runbooks.map((one) => ({ ...one, title: titleIn(one, lang) }))) {
    const topic = topics.get(r.topic) ?? { name: topicIn(r, lang), dir: titleDir(r, lang), order: Number.MAX_SAFE_INTEGER, runbooks: [] }
    topic.order = Math.min(topic.order, r.order ?? Number.MAX_SAFE_INTEGER)
    topic.runbooks.push(r)
    topics.set(r.topic, topic)
  }
  for (const topic of topics.values()) topic.runbooks.sort((a, b) => PLATFORM_ORDER.indexOf(a.platform) - PLATFORM_ORDER.indexOf(b.platform) || a.title.localeCompare(b.title))
  return [...topics.values()].sort((a, b) => a.order - b.order || a.name.localeCompare(b.name))
}

/** What a search looks in: the title and topic in every language the runbook is written in. */
function searchText(r: RunbookSummary): string {
  const others = Object.values(r.languages ?? {}).flatMap((l) => [l.title, l.topic ?? ''])
  return [r.title, r.topic, ...others].join(' ').toLowerCase()
}

function TopicCard({ topic }: { topic: Topic }) {
  const platforms = new Set(topic.runbooks.map((r) => r.platform))
  const steps = topic.runbooks.some((r) => r.kind === 'runbook')
  const missing = steps && !platforms.has('any') ? ['kubernetes', 'vms'].filter((p) => !platforms.has(p)) : []
  return (
    <Card title={<span dir={topic.dir}>{topic.name}</span>} size="small" style={{ height: '100%' }}>
      <Flex vertical gap={10}>
        {topic.runbooks.map((r) => (
          <Link key={r.slug} to={`/runbooks/${r.slug}`} className="esm-runbook-option">
            <Flex vertical gap={2}>
              <Flex gap={6} align="center" wrap>
                <Typography.Text strong>{platformLabel(r.platform)}</Typography.Text>
                <KindTag kind={r.kind} />
              </Flex>
              <Typography.Text type="secondary" dir={titleDir(r, runbookLanguage())} style={{ fontSize: 13 }}>
                {r.title}
              </Typography.Text>
            </Flex>
          </Link>
        ))}
        {missing.map((p) => (
          <Typography.Text key={p} type="secondary" style={{ fontSize: 13 }}>
            {t('{platform}: not written yet', { platform: platformLabel(p) })}
          </Typography.Text>
        ))}
      </Flex>
    </Card>
  )
}

const FILE_COLUMNS = [
  {
    key: 'name',
    width: 280,
    render: (_: unknown, f: RunbookFileSummary) => (
      <Link to={`/runbooks/files/${f.id}`} dir="ltr" style={{ fontFamily: 'var(--esm-mono, monospace)' }}>
        {f.path.split('/').pop()}
      </Link>
    ),
  },
  {
    key: 'summary',
    render: (_: unknown, f: RunbookFileSummary) => (
      <Typography.Text type="secondary" dir="auto">
        {f.summary}
      </Typography.Text>
    ),
  },
  { key: 'kind', width: 140, align: 'end' as const, render: (_: unknown, f: RunbookFileSummary) => <Tag>{fileKindLabel(f.kind)}</Tag> },
]

function FileRows({ files }: { files: RunbookFileSummary[] }) {
  return <Table<RunbookFileSummary> rowKey="id" size="small" showHeader={false} pagination={false} dataSource={files} columns={FILE_COLUMNS} />
}

/** The scripts and files under the runbook that uses them, in the order the runbook names them. A file that
 * several runbooks use shows under each of them. */
function FilesByRunbook({ library, platform, query }: { library: RunbookLibrary; platform: string; query: string }) {
  const q = query.trim().toLowerCase()
  const byId = new Map(library.files.map((f) => [f.id, f]))
  const matches = (f: RunbookFileSummary) => !q || `${f.path} ${f.summary}`.toLowerCase().includes(q)
  const shown = library.runbooks.filter((r) => platform === 'all' || r.platform === platform || r.platform === 'any')
  const groups = topicsOf(shown)
    .flatMap((topic) => topic.runbooks)
    .map((r) => {
      const all = (library.uses[r.slug] ?? []).map((id) => byId.get(id)).filter((f): f is RunbookFileSummary => !!f)
      const titled = !!q && searchText(r).includes(q)
      return { runbook: r, files: titled ? all : all.filter(matches) }
    })
    .filter((g) => g.files.length)
  const named = new Set(Object.values(library.uses).flat())
  const others = platform === 'all' ? library.files.filter((f) => !named.has(f.id) && matches(f)) : []

  if (!groups.length && !others.length) return <Empty description={t('No file matches')} />
  return (
    <Flex vertical gap={16}>
      {groups.map(({ runbook: r, files }) => (
        <Card
          key={r.slug}
          size="small"
          title={
            <Flex gap={8} align="center" wrap>
              <Link to={`/runbooks/${r.slug}`} dir={titleDir(r, runbookLanguage())}>
                {r.title}
              </Link>
            </Flex>
          }
          extra={
            <Flex gap={6} align="center">
              <Typography.Text type="secondary" dir={titleDir(r, runbookLanguage())} style={{ fontSize: 12 }}>
                {topicIn(r, runbookLanguage())}
              </Typography.Text>
              <Tag color={r.platform === 'vms' ? 'geekblue' : 'cyan'}>{platformLabel(r.platform)}</Tag>
            </Flex>
          }
        >
          <FileRows files={files} />
        </Card>
      ))}
      {others.length > 0 && (
        <Card size="small" title={t('Not named in any runbook')}>
          <FileRows files={others} />
        </Card>
      )}
    </Flex>
  )
}

/** The DBA team's runbooks by topic, with an option per platform; their scripts and files; their variables. */
export function RunbooksPage() {
  const library = useLibrary()
  const builtin = useBuiltin()
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') ?? 'topics'
  const [platform, setPlatform] = useState<string>('all')
  const [query, setQuery] = useState('')
  const [importing, setImporting] = useState<ImportSource | null>(null)
  const [fileView, setFileView] = useState<string>('runbook')

  const topics = useMemo(() => {
    const q = query.trim().toLowerCase()
    const shown = (library.data?.runbooks ?? []).filter(
      (r) =>
        (platform === 'all' || r.platform === platform || r.platform === 'any') &&
        (!q || `${searchText(r)} ${r.path.toLowerCase()}`.includes(q)),
    )
    return topicsOf(shown)
  }, [library.data, platform, query])
  const files = useMemo(() => {
    const q = query.trim().toLowerCase()
    return (library.data?.files ?? []).filter((f) => !q || `${f.path} ${f.summary}`.toLowerCase().includes(q))
  }, [library.data, query])

  if (library.isPending) return <Skeleton active />
  if (library.isError) return <Alert type="error" showIcon title={library.error.message} />
  const empty = library.data.runbooks.length === 0
  const latest = library.data.runbooks.reduce<RunbookSummary | null>((a, r) => (!a || (r.imported_at ?? '') > (a.imported_at ?? '') ? r : a), null)

  return (
    <Flex vertical gap={16}>
      <Flex justify="space-between" align="start" gap={12} wrap>
        <Flex vertical gap={4}>
          <Typography.Title level={3} style={{ margin: 0 }}>
            {t('Runbooks')}
          </Typography.Title>
          <Typography.Text type="secondary">
            {latest?.imported_at
              ? t('The DBA team runbooks and scripts, from git. Last import {when} by {user}.', { when: ago(latest.imported_at), user: latest.imported_by ?? '?' })
              : t('The DBA team runbooks and scripts, from git.')}
          </Typography.Text>
        </Flex>
        <Button type="primary" icon={<ImportOutlined />} onClick={() => setImporting('zip')}>
          {t('Import from git')}
        </Button>
      </Flex>

      {!empty && builtin.data?.available && builtin.data.newer > 0 && (
        <Alert
          type="info"
          showIcon
          title={t('ES Manager comes with {count} new or updated runbooks and scripts, from git as of {date}.', {
            count: builtin.data.newer,
            date: date(builtin.data.committed_at),
          })}
          action={
            <Button size="small" type="primary" onClick={() => setImporting('builtin')}>
              {t('Review and import')}
            </Button>
          }
        />
      )}

      {empty ? (
        <Card>
          <Empty description={t('No runbooks yet')}>
            <Flex vertical gap={12} align="center">
              <Typography.Paragraph style={{ maxWidth: 640, margin: 0 }}>
                {t('Download your runbooks repository as a .zip and import it. Every Markdown file that starts with this header becomes a runbook; the scripts and templates in its folder come with it.')}
              </Typography.Paragraph>
              <pre dir="ltr" style={{ textAlign: 'start', margin: 0, padding: 12, borderRadius: 8, background: 'rgba(127,127,127,0.08)' }}>
                {HEADER}
              </pre>
              <Flex gap={8} wrap justify="center">
                {builtin.data?.available && (
                  <Button type="primary" icon={<ImportOutlined />} onClick={() => setImporting('builtin')}>
                    {t('Import the runbooks that come with ES Manager')}
                  </Button>
                )}
                <Button type={builtin.data?.available ? 'default' : 'primary'} icon={<ImportOutlined />} onClick={() => setImporting('zip')}>
                  {t('Import from git')}
                </Button>
              </Flex>
            </Flex>
          </Empty>
        </Card>
      ) : (
        <Tabs
          activeKey={tab}
          onChange={(key) => setParams(key === 'topics' ? {} : { tab: key }, { replace: true })}
          tabBarExtraContent={
            tab !== 'variables' ? (
              <Input
                allowClear
                prefix={<SearchOutlined />}
                placeholder={tab === 'files' ? t('Search files') : t('Search runbooks')}
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                style={{ width: 240 }}
              />
            ) : undefined
          }
          items={[
            {
              key: 'topics',
              label: (
                <span>
                  <FileTextOutlined /> {t('Runbooks')}
                </span>
              ),
              children: (
                <Flex vertical gap={12}>
                  <Segmented
                    value={platform}
                    onChange={(value) => setPlatform(String(value))}
                    options={[
                      { value: 'all', label: t('All platforms') },
                      { value: 'kubernetes', label: platformLabel('kubernetes') },
                      { value: 'vms', label: platformLabel('vms') },
                    ]}
                    style={{ alignSelf: 'start' }}
                  />
                  {topics.length ? (
                    <Row gutter={[16, 16]}>
                      {topics.map((topic) => (
                        <Col key={topic.name} xs={24} md={12} xl={8}>
                          <TopicCard topic={topic} />
                        </Col>
                      ))}
                    </Row>
                  ) : (
                    <Empty description={t('No runbook matches')} />
                  )}
                </Flex>
              ),
            },
            {
              key: 'files',
              label: (
                <span>
                  <CodeOutlined /> {t('Scripts and files')} ({library.data.files.length})
                </span>
              ),
              children: (
                <Flex vertical gap={12}>
                  <Flex gap={12} wrap>
                    <Segmented
                      value={fileView}
                      onChange={(value) => setFileView(String(value))}
                      options={[
                        { value: 'runbook', label: t('By runbook') },
                        { value: 'list', label: t('All files') },
                      ]}
                    />
                    {fileView === 'runbook' && (
                      <Segmented
                        value={platform}
                        onChange={(value) => setPlatform(String(value))}
                        options={[
                          { value: 'all', label: t('All platforms') },
                          { value: 'kubernetes', label: platformLabel('kubernetes') },
                          { value: 'vms', label: platformLabel('vms') },
                        ]}
                      />
                    )}
                  </Flex>
                  {fileView === 'runbook' ? (
                    <FilesByRunbook library={library.data} platform={platform} query={query} />
                  ) : (
                    <Table<RunbookFileSummary>
                      rowKey="id"
                      size="small"
                      dataSource={files}
                      pagination={{ pageSize: 50, hideOnSinglePage: true }}
                      columns={[
                        {
                          title: t('File'),
                          dataIndex: 'path',
                          render: (path: string, f) => (
                            <Flex vertical>
                              <Link to={`/runbooks/files/${f.id}`}>{path.split('/').pop()}</Link>
                              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                                {path}
                              </Typography.Text>
                            </Flex>
                          ),
                        },
                        { title: t('What it does'), dataIndex: 'summary', render: (summary: string) => <Typography.Text type="secondary">{summary}</Typography.Text> },
                        { title: t('Kind'), dataIndex: 'kind', width: 160, render: (kind: string) => <Tag>{fileKindLabel(kind)}</Tag> },
                        { title: t('Imported'), dataIndex: 'imported_at', width: 160, render: (when: string | null) => ago(when) },
                      ]}
                    />
                  )}
                </Flex>
              ),
            },
            {
              key: 'variables',
              label: t('Your values'),
              children: (
                <Card style={{ maxWidth: 820 }}>
                  <VariablesForm />
                </Card>
              ),
            },
          ]}
        />
      )}
      <ImportModal open={importing !== null} initialSource={importing ?? 'zip'} onClose={() => setImporting(null)} />
    </Flex>
  )
}
