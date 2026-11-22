import { BookOutlined, DownloadOutlined, ImportOutlined, PlusOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Card, Col, Empty, Flex, Input, Row, Segmented, Skeleton, Tag, Typography } from 'antd'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'

import { api, type GuideSummary, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { t } from '../../i18n'
import { ago } from '../../utils/format'
import { ImportModal } from './ImportModal'
import { TeamOnlyTag } from './shared'

function GuideCard({ guide }: { guide: GuideSummary }) {
  return (
    <Card size="small" style={{ height: '100%' }}>
      <Flex vertical gap={6}>
        <Flex gap={8} align="baseline" wrap>
          <Link to={`/guides/${guide.slug}`}>
            <Typography.Text strong style={{ fontSize: 15 }}>
              {guide.title}
            </Typography.Text>
          </Link>
          {guide.audience === 'team' && <TeamOnlyTag />}
        </Flex>
        {guide.summary && (
          <Typography.Paragraph type="secondary" ellipsis={{ rows: 2 }} style={{ margin: 0 }}>
            {guide.summary}
          </Typography.Paragraph>
        )}
        <Flex gap={4} wrap>
          {guide.tags.map((tag) => (
            <Tag key={tag}>{tag}</Tag>
          ))}
        </Flex>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {guide.updated_by
            ? t('Updated {when} by {user}', { when: ago(guide.updated_at), user: guide.updated_by })
            : t('Updated {when}', { when: ago(guide.updated_at) })}
        </Typography.Text>
      </Flex>
    </Card>
  )
}

/** Guides for the teams (how to do things with Elasticsearch here) and the DBA team's runbooks. */
export function GuidesPage() {
  const { hasRole } = useAuth()
  const isAdmin = hasRole('admin')
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const q = params.get('q') ?? ''
  const category = params.get('category') ?? ''
  const [search, setSearch] = useState(q)
  const [importing, setImporting] = useState(false)

  useEffect(() => {
    const timer = setTimeout(() => {
      if (search.trim() === q) return
      const next = new URLSearchParams(params)
      if (search.trim()) next.set('q', search.trim())
      else next.delete('q')
      setParams(next, { replace: true })
    }, 300)
    return () => clearTimeout(timer)
  }, [search, q, params, setParams])

  const guides = useQuery({
    queryKey: ['guides', q, category],
    queryFn: async (): Promise<GuideSummary[]> =>
      unwrap(await api.GET('/api/guides', { params: { query: { q: q || undefined, category: category || undefined } } })),
  })
  const categories = useQuery({
    queryKey: ['guide-categories'],
    queryFn: async (): Promise<string[]> => unwrap(await api.GET('/api/guides/categories')),
  })

  const groups = new Map<string, GuideSummary[]>()
  for (const guide of guides.data ?? []) {
    const name = guide.category ?? ''
    groups.set(name, [...(groups.get(name) ?? []), guide])
  }
  const chooseCategory = (value: string) => {
    const next = new URLSearchParams(params)
    if (value) next.set('category', value)
    else next.delete('category')
    setParams(next, { replace: true })
  }

  return (
    <Flex vertical gap={16}>
      <Flex justify="space-between" align="center" wrap gap={8}>
        <Typography.Title level={3} style={{ margin: 0 }}>
          {t('Guides')}
        </Typography.Title>
        {isAdmin && (
          <Flex gap={8} wrap className="esm-no-print">
            <Button type="primary" icon={<PlusOutlined />} onClick={() => navigate('/guides/new')}>
              {t('New guide')}
            </Button>
            <Button icon={<ImportOutlined />} onClick={() => setImporting(true)}>
              {t('Import files…')}
            </Button>
            <Button icon={<DownloadOutlined />} href="/api/guides/export" download>
              {t('Export all (.zip)')}
            </Button>
          </Flex>
        )}
      </Flex>
      <Typography.Text type="secondary">
        {isAdmin
          ? t('Guides show the teams how to do things with Elasticsearch here, step by step. Runbooks are for the DBA team only.')
          : t('How to do things with Elasticsearch here, step by step.')}
      </Typography.Text>
      <Flex gap={12} wrap align="center" data-tour="guides-search">
        <Input.Search
          allowClear
          placeholder={t('Search the guides')}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          style={{ maxWidth: 360 }}
        />
        {(categories.data?.length ?? 0) > 0 && (
          <Segmented
            value={category}
            onChange={(value) => chooseCategory(String(value))}
            options={[{ value: '', label: t('All') }, ...(categories.data ?? []).map((c) => ({ value: c, label: c }))]}
          />
        )}
      </Flex>
      {guides.isError && <Alert type="error" showIcon title={guides.error.message} />}
      {guides.isPending ? (
        <Skeleton active />
      ) : guides.data?.length ? (
        <Flex vertical gap={16} data-tour="guides-list">
          {[...groups.entries()].map(([name, items]) => (
          <Flex key={name || '-'} vertical gap={8}>
            <Typography.Title level={5} style={{ margin: 0 }}>
              {name || t('Other')}
            </Typography.Title>
            <Row gutter={[12, 12]}>
              {items.map((guide) => (
                <Col key={guide.slug} xs={24} md={12} xl={8}>
                  <GuideCard guide={guide} />
                </Col>
              ))}
            </Row>
          </Flex>
          ))}
        </Flex>
      ) : (
        <Empty
          image={<BookOutlined style={{ fontSize: 48, opacity: 0.4 }} />}
          description={
            q || category
              ? t('No guide matches.')
              : isAdmin
                ? t('No guides yet. Write the first one, or import your Word, Markdown and text files.')
                : t('No guides yet.')
          }
        />
      )}
      {isAdmin && <ImportModal open={importing} onClose={() => setImporting(false)} />}
    </Flex>
  )
}
