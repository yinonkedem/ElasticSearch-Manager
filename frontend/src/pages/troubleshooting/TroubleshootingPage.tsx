import { useQueries } from '@tanstack/react-query'
import { Alert, Card, Col, Empty, Flex, Input, List, Row, Skeleton, Tag, Typography } from 'antd'
import { useMemo, useState } from 'react'
import { Link } from 'react-router'

import { api, type GuideSummary, type RunbookLibrary, unwrap } from '../../api/client'
import { language, t } from '../../i18n'
import { CATEGORIES, troublesIn } from '../../troubleshooting/articles'
import { FoundTag, topicOf, useTrouble, worst } from './shared'

/** Guides tagged "troubleshooting" and runbooks of kind troubleshooting: the team's own entries. */
const TAG = 'troubleshooting'

function useOwnEntries() {
  const [guides, runbooks] = useQueries({
    queries: [
      { queryKey: ['guides', 'tag', TAG], queryFn: async (): Promise<GuideSummary[]> => unwrap(await api.GET('/api/guides', { params: { query: { tag: TAG } } })) },
      { queryKey: ['runbooks'], queryFn: async (): Promise<RunbookLibrary> => unwrap(await api.GET('/api/runbooks')) },
    ],
  })
  return {
    loading: guides.isPending || runbooks.isPending,
    entries: [
      ...(guides.data ?? []).map((g) => ({ key: `guide:${g.slug}`, title: g.title, summary: g.summary ?? '', to: `/guides/${g.slug}`, kind: t('Guide') })),
      ...(runbooks.data?.runbooks ?? [])
        .filter((r) => r.kind === TAG)
        .map((r) => ({ key: `runbook:${r.slug}`, title: r.title, summary: r.topic, to: `/runbooks/${r.slug}`, kind: t('Runbook') })),
    ],
  }
}

/** Common Elasticsearch problems, how to see and fix them, and where the last scans found them. */
export function TroubleshootingPage() {
  const report = useTrouble()
  const own = useOwnEntries()
  const [q, setQ] = useState('')
  const articles = useMemo(() => troublesIn(language()), [])
  const needle = q.trim().toLowerCase()
  const shown = articles.filter((a) => !needle || `${a.title} ${a.summary} ${a.body}`.toLowerCase().includes(needle))
  const foundNow = articles
    .map((a) => ({ article: a, found: topicOf(report.data, a.slug)?.found ?? [] }))
    .filter((x) => x.found.length)
    .sort((x, y) => (worst(x.found) ?? '').localeCompare(worst(y.found) ?? ''))

  return (
    <Flex vertical gap={16}>
      <Flex vertical gap={4}>
        <Typography.Title level={3} style={{ margin: 0 }}>
          {t('Troubleshooting')}
        </Typography.Title>
        <Typography.Text type="secondary">
          {t(
            'Common Elasticsearch problems: how to see them, and how to fix them in Kibana Dev Tools or on the servers. Each one says where the last scans found it, from what they stored: no request goes to the clusters. Scan a cluster for its state now.',
          )}
        </Typography.Text>
      </Flex>

      {report.isPending ? (
        <Skeleton active paragraph={{ rows: 2 }} />
      ) : report.isError ? (
        <Alert type="error" showIcon title={t('Could not check the clusters')} description={String(report.error)} />
      ) : foundNow.length ? (
        <Alert
          type={foundNow.some((x) => worst(x.found) === 'critical') ? 'error' : 'warning'}
          showIcon
          title={t('Found now in the last scans')}
          description={
            <Flex vertical gap={4}>
              {foundNow.map(({ article, found }) => (
                <Flex key={article.slug} gap={8} align="center" wrap>
                  <Link to={`/troubleshooting/${article.slug}`}>{article.title}</Link>
                  <FoundTag found={found} />
                </Flex>
              ))}
            </Flex>
          }
        />
      ) : (
        <Alert type="success" showIcon title={t('None of these problems is in the last scans of your clusters.')} />
      )}

      <Input.Search allowClear placeholder={t('Search the problems')} value={q} onChange={(e) => setQ(e.target.value)} style={{ maxWidth: 420 }} />

      {CATEGORIES.map((category) => {
        const inCategory = shown.filter((a) => a.category === category.key)
        if (!inCategory.length) return null
        return (
          <Flex key={category.key} vertical gap={8}>
            <Typography.Title level={5} style={{ margin: 0 }}>
              {t(category.title)}
            </Typography.Title>
            <Row gutter={[12, 12]}>
              {inCategory.map((article) => (
                <Col key={article.slug} xs={24} md={12} xl={8}>
                  <Link to={`/troubleshooting/${article.slug}`}>
                    <Card size="small" hoverable style={{ height: '100%' }}>
                      <Flex vertical gap={6}>
                        <Typography.Text strong dir="auto">
                          {article.title}
                        </Typography.Text>
                        <Typography.Text type="secondary" dir="auto">
                          {article.summary}
                        </Typography.Text>
                        <div>
                          <FoundTag found={topicOf(report.data, article.slug)?.found ?? []} />
                        </div>
                      </Flex>
                    </Card>
                  </Link>
                </Col>
              ))}
            </Row>
          </Flex>
        )
      })}
      {!shown.length && <Empty description={t('No problem matches the search')} />}

      <Flex vertical gap={8}>
        <Typography.Title level={5} style={{ margin: 0 }}>
          {t("Your team's entries")}
        </Typography.Title>
        <Typography.Text type="secondary">
          {t('Guides with the tag {tag}, and runbooks whose header says {kind}, show here too.', { tag: TAG, kind: 'kind: troubleshooting' })}
        </Typography.Text>
        {own.loading ? (
          <Skeleton active paragraph={{ rows: 1 }} />
        ) : own.entries.length ? (
          <List
            size="small"
            bordered
            dataSource={own.entries.filter((e) => !needle || `${e.title} ${e.summary}`.toLowerCase().includes(needle))}
            renderItem={(entry) => (
              <List.Item>
                <Flex gap={8} align="center" wrap>
                  <Tag>{entry.kind}</Tag>
                  <Link to={entry.to}>{entry.title}</Link>
                  <Typography.Text type="secondary">{entry.summary}</Typography.Text>
                </Flex>
              </List.Item>
            )}
          />
        ) : (
          <Typography.Text type="secondary">{t('None yet.')}</Typography.Text>
        )}
      </Flex>
    </Flex>
  )
}
