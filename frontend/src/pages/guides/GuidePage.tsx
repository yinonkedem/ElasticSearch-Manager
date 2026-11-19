import { DeleteOutlined, EditOutlined, HistoryOutlined, PrinterOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Breadcrumb, Button, Card, Col, Drawer, Flex, Modal, Row, Skeleton, Table, Tag, Typography } from 'antd'
import { useCallback, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { api, type Guide, type GuideVersion, type GuideVersionDetail, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { type Checklist, countTasks, Markdown, outline } from '../../components/Markdown'
import { t } from '../../i18n'
import { ago, dateTime } from '../../utils/format'
import { TeamOnlyTag } from './shared'

/** Ticks of a guide's checklist, kept in this browser only (a person going through a runbook). */
function useChecklist(slug: string): Checklist & { clear: () => void } {
  const key = `esm.checklist.${slug}`
  const [checked, setChecked] = useState<ReadonlySet<number>>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(key) ?? '[]') as unknown
      return new Set(Array.isArray(saved) ? saved.filter((n): n is number => typeof n === 'number') : [])
    } catch {
      return new Set()
    }
  })
  const save = useCallback(
    (next: Set<number>) => {
      setChecked(next)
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
    checked,
    toggle: (index) => {
      const next = new Set(checked)
      if (next.has(index)) next.delete(index)
      else next.add(index)
      save(next)
    },
    clear: () => save(new Set()),
  }
}

function Contents({ body }: { body: string }) {
  const headings = useMemo(() => outline(body), [body])
  if (headings.length < 2) return null
  const top = Math.min(...headings.map((h) => h.level))
  return (
    <Card size="small" title={t('Contents')} className="esm-no-print" style={{ position: 'sticky', top: 16 }}>
      <Flex vertical gap={4}>
        {headings.map((heading) => (
          <a
            key={heading.id}
            href={`#${heading.id}`}
            dir="auto"
            style={{ paddingInlineStart: (heading.level - top) * 12 }}
            onClick={(event) => {
              event.preventDefault()
              document.getElementById(heading.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
            }}
          >
            {heading.text}
          </a>
        ))}
      </Flex>
    </Card>
  )
}

function History({ guide, open, onClose }: { guide: Guide; open: boolean; onClose: () => void }) {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [shown, setShown] = useState<number | null>(null)
  const path = { params: { path: { slug: guide.slug } } }
  const versions = useQuery({
    queryKey: ['guide-versions', guide.slug],
    enabled: open,
    queryFn: async (): Promise<GuideVersion[]> => unwrap(await api.GET('/api/guides/{slug}/versions', path)),
  })
  const detail = useQuery({
    queryKey: ['guide-version', guide.slug, shown],
    enabled: shown !== null,
    queryFn: async (): Promise<GuideVersionDetail> =>
      unwrap(await api.GET('/api/guides/{slug}/versions/{version}', { params: { path: { slug: guide.slug, version: shown ?? 0 } } })),
  })
  const restore = useMutation({
    mutationFn: async (version: number) =>
      unwrap(await api.POST('/api/guides/{slug}/versions/{version}/restore', { params: { path: { slug: guide.slug, version } } })),
    onSuccess: (restored) => {
      void message.success(t('Version {version} is back, as version {new}', { version: shown, new: restored.version }))
      setShown(null)
      onClose()
      void queryClient.invalidateQueries({ queryKey: ['guide', guide.slug] })
      void queryClient.invalidateQueries({ queryKey: ['guide-versions', guide.slug] })
      void queryClient.invalidateQueries({ queryKey: ['guides'] })
    },
  })
  return (
    <Drawer open={open} onClose={onClose} title={t('Versions of {title}', { title: guide.title })} size="large">
      {versions.isError && <Alert type="error" showIcon title={versions.error.message} />}
      <Table<GuideVersion>
        rowKey="version"
        size="small"
        loading={versions.isPending}
        dataSource={versions.data}
        pagination={{ pageSize: 20, hideOnSinglePage: true }}
        columns={[
          { title: t('Version'), dataIndex: 'version', width: 80 },
          { title: t('Title'), dataIndex: 'title' },
          { title: t('Saved'), key: 'saved', render: (_, v) => `${dateTime(v.saved_at)}${v.saved_by ? ` · ${v.saved_by}` : ''}` },
          {
            title: '',
            key: 'open',
            render: (_, v) =>
              v.version === guide.version ? (
                <Tag>{t('current')}</Tag>
              ) : (
                <Button size="small" onClick={() => setShown(v.version)}>
                  {t('View')}
                </Button>
              ),
          },
        ]}
      />
      <Modal
        open={shown !== null}
        title={t('Version {version}', { version: shown })}
        width={900}
        onCancel={() => setShown(null)}
        okText={t('Restore this version')}
        confirmLoading={restore.isPending}
        onOk={() => shown !== null && restore.mutate(shown)}
      >
        {restore.isError && <Alert type="error" showIcon title={restore.error.message} style={{ marginBottom: 12 }} />}
        {detail.isPending ? (
          <Skeleton active />
        ) : detail.data ? (
          <Flex vertical gap={8}>
            <Typography.Title level={4} style={{ margin: 0 }}>
              {detail.data.title}
            </Typography.Title>
            <Markdown text={detail.data.body} />
          </Flex>
        ) : null}
      </Modal>
    </Drawer>
  )
}

/** One guide or runbook. */
export function GuidePage() {
  const { slug = '' } = useParams()
  const { hasRole } = useAuth()
  const isAdmin = hasRole('admin')
  const navigate = useNavigate()
  const { modal, message } = App.useApp()
  const queryClient = useQueryClient()
  const [history, setHistory] = useState(false)
  const checklist = useChecklist(slug)
  const guide = useQuery({
    queryKey: ['guide', slug],
    queryFn: async (): Promise<Guide> => unwrap(await api.GET('/api/guides/{slug}', { params: { path: { slug } } })),
  })
  const remove = useMutation({
    mutationFn: async () => unwrap(await api.DELETE('/api/guides/{slug}', { params: { path: { slug } } })),
    onSuccess: () => {
      void message.success(t('Guide deleted'))
      void queryClient.invalidateQueries({ queryKey: ['guides'] })
      navigate('/guides')
    },
    onError: (error) => void message.error(error.message),
  })
  const tasks = useMemo(() => countTasks(guide.data?.body ?? ''), [guide.data?.body])

  if (guide.isPending) return <Skeleton active />
  if (guide.isError) return <Alert type="error" showIcon title={guide.error.message} />
  const g = guide.data
  const done = [...checklist.checked].filter((n) => n < tasks).length

  return (
    <Flex vertical gap={12}>
      <Breadcrumb
        className="esm-no-print"
        items={[{ title: <Link to="/guides">{t('Guides')}</Link> }, ...(g.category ? [{ title: <Link to={`/guides?category=${encodeURIComponent(g.category)}`}>{g.category}</Link> }] : [])]}
      />
      <Flex justify="space-between" align="start" gap={12} wrap>
        <Flex vertical gap={4} style={{ minWidth: 0, flex: 1 }}>
          <Flex gap={8} align="center" wrap>
            <Typography.Title level={3} style={{ margin: 0 }} dir="auto">
              {g.title}
            </Typography.Title>
            {g.audience === 'team' && <TeamOnlyTag />}
          </Flex>
          {g.summary && (
            <Typography.Text type="secondary" dir="auto">
              {g.summary}
            </Typography.Text>
          )}
          <Flex gap={4} wrap align="center">
            {g.tags.map((tag) => (
              <Tag key={tag}>{tag}</Tag>
            ))}
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {g.updated_by ? t('Version {version}, updated {when} by {user}', { version: g.version, when: ago(g.updated_at), user: g.updated_by }) : t('Version {version}', { version: g.version })}
            </Typography.Text>
          </Flex>
        </Flex>
        <Flex gap={8} wrap className="esm-no-print">
          <Button icon={<PrinterOutlined />} onClick={() => window.print()}>
            {t('Print')}
          </Button>
          {isAdmin && (
            <>
              <Button icon={<HistoryOutlined />} onClick={() => setHistory(true)}>
                {t('Versions')}
              </Button>
              <Button type="primary" icon={<EditOutlined />} onClick={() => navigate(`/guides/${g.slug}/edit`)}>
                {t('Edit')}
              </Button>
              <Button
                danger
                icon={<DeleteOutlined />}
                loading={remove.isPending}
                onClick={() =>
                  modal.confirm({
                    title: t('Delete the guide {title}?', { title: g.title }),
                    content: t('Its versions and pictures are deleted too. An export (.zip) keeps a copy.'),
                    okText: t('Delete'),
                    okButtonProps: { danger: true },
                    onOk: () => remove.mutate(),
                  })
                }
              >
                {t('Delete')}
              </Button>
            </>
          )}
        </Flex>
      </Flex>
      {tasks > 0 && (
        <Flex gap={8} align="center" className="esm-no-print">
          <Typography.Text>{t('{done} of {total} steps done', { done, total: tasks })}</Typography.Text>
          {done > 0 && (
            <Button size="small" type="link" onClick={checklist.clear}>
              {t('Start over')}
            </Button>
          )}
        </Flex>
      )}
      <Row gutter={[16, 16]}>
        <Col xs={24} xl={18}>
          <Card>{g.body.trim() ? <Markdown text={g.body} checklist={checklist} /> : <Typography.Text type="secondary">{t('This guide is empty.')}</Typography.Text>}</Card>
        </Col>
        <Col xs={0} xl={6}>
          <Contents body={g.body} />
        </Col>
      </Row>
      {isAdmin && <History guide={g} open={history} onClose={() => setHistory(false)} />}
    </Flex>
  )
}
