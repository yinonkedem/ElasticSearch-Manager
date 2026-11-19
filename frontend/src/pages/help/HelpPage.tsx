import { CompassOutlined, QuestionCircleOutlined } from '@ant-design/icons'
import { Button, Card, Col, Empty, Flex, Input, Row, Typography } from 'antd'
import { useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router'

import { useAuth } from '../../auth/AuthContext'
import { type Audience, articlesFor, type HelpArticle } from '../../help/articles'
import { findTour } from '../../help/tours'
import { language, msg, t } from '../../i18n'

export const SECTIONS: { audience: Audience; title: string; description: string }[] = [
  {
    audience: 'everyone',
    title: msg('For teams'),
    description: msg('Ask for Elasticsearch, follow your request, use what was set up, and find your data.'),
  },
  {
    audience: 'viewer',
    title: msg('Seeing the clusters'),
    description: msg('The fleet, the data catalog, activity, the advisor and the reports.'),
  },
  {
    audience: 'admin',
    title: msg('For the DBA team'),
    description: msg('Set up a portal, review and set up requests, own the data, write guides, run automations.'),
  },
]

/** Where a tour of an article starts: its page, with ?tour=. */
export function tourStart(article: HelpArticle): string | null {
  const tour = findTour(article.tour)
  if (!tour) return null
  const page: Record<string, string> = {
    welcome: '/',
    request: '/requests/new',
    guides: '/guides',
  }
  return page[tour.id] ? `${page[tour.id]}?tour=${tour.id}` : null
}

function ArticleCard({ article }: { article: HelpArticle }) {
  const navigate = useNavigate()
  const tour = tourStart(article)
  return (
    <Card size="small" style={{ height: '100%' }}>
      <Flex vertical gap={6} style={{ height: '100%' }}>
        <Link to={`/help/${article.slug}`}>
          <Typography.Text strong style={{ fontSize: 15 }} dir="auto">
            {article.title}
          </Typography.Text>
        </Link>
        <Typography.Text type="secondary" dir="auto">
          {article.summary}
        </Typography.Text>
        {tour && (
          <Button size="small" type="link" icon={<CompassOutlined />} style={{ padding: 0, alignSelf: 'start' }} onClick={() => void navigate(tour)}>
            {t('Show me on the page')}
          </Button>
        )}
      </Flex>
    </Card>
  )
}

/** ES Manager's own help: how to use every page, for teams, for those who see the clusters, and for the DBA team. */
export function HelpPage() {
  const { hasRole } = useAuth()
  const [query, setQuery] = useState('')
  const lang = language()
  const articles = useMemo(
    () => articlesFor(lang, (audience) => audience === 'everyone' || hasRole(audience)),
    [lang, hasRole],
  )
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
  const found = words.length
    ? articles.filter((a) => words.every((word) => `${a.title} ${a.summary} ${a.body}`.toLowerCase().includes(word)))
    : articles

  return (
    <Flex vertical gap={16} style={{ maxWidth: 1200 }}>
      <Flex gap={8} align="center">
        <QuestionCircleOutlined style={{ fontSize: 22 }} />
        <Typography.Title level={3} style={{ margin: 0 }}>
          {t('Help')}
        </Typography.Title>
      </Flex>
      <Typography.Text type="secondary">
        {t('How to use ES Manager, page by page. The help button (?) at the top of every page opens the article for that page, and can show you around it.')}
      </Typography.Text>
      <Input.Search allowClear placeholder={t('Search the help')} value={query} onChange={(e) => setQuery(e.target.value)} style={{ maxWidth: 420 }} />
      {SECTIONS.map((section) => {
        const items = found.filter((a) => a.audience === section.audience)
        if (!items.length) return null
        return (
          <Flex key={section.audience} vertical gap={8}>
            <Typography.Title level={4} style={{ margin: 0 }}>
              {t(section.title)}
            </Typography.Title>
            <Typography.Text type="secondary">{t(section.description)}</Typography.Text>
            <Row gutter={[12, 12]}>
              {items.map((article) => (
                <Col key={article.slug} xs={24} md={12} xl={8}>
                  <ArticleCard article={article} />
                </Col>
              ))}
            </Row>
          </Flex>
        )
      })}
      {!found.length && <Empty description={t('Nothing in the help matches.')} />}
    </Flex>
  )
}
