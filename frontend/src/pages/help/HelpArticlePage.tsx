import { ArrowLeftOutlined, ArrowRightOutlined, CompassOutlined, PrinterOutlined } from '@ant-design/icons'
import { Alert, Breadcrumb, Button, Card, Col, Flex, Row, Typography } from 'antd'
import { useEffect, useMemo } from 'react'
import { Link, useNavigate, useParams } from 'react-router'

import { useAuth } from '../../auth/AuthContext'
import { Contents } from '../../components/Contents'
import { Markdown } from '../../components/Markdown'
import { articlesFor, findArticle } from '../../help/articles'
import { isRtl, language, t } from '../../i18n'
import { SECTIONS, tourStart } from './HelpPage'

/** One help article, with its contents beside it and the next and previous ones of its section. */
export function HelpArticlePage() {
  const { slug = '' } = useParams()
  const { hasRole } = useAuth()
  const navigate = useNavigate()
  const lang = language()
  const article = findArticle(slug, lang)
  const allowed = !!article && (article.audience === 'everyone' || hasRole(article.audience))
  const siblings = useMemo(
    () => (article ? articlesFor(lang, (audience) => audience === article.audience) : []),
    [article, lang],
  )
  useEffect(() => {
    window.scrollTo?.(0, 0)
  }, [slug])

  if (!article || !allowed) {
    return (
      <Flex vertical gap={12}>
        <Alert type="warning" showIcon title={t('This help article does not exist.')} />
        <Link to="/help">{t('All help')}</Link>
      </Flex>
    )
  }
  const at = siblings.findIndex((a) => a.slug === article.slug)
  const previous = at > 0 ? siblings[at - 1] : undefined
  const next = at >= 0 && at < siblings.length - 1 ? siblings[at + 1] : undefined
  const section = SECTIONS.find((s) => s.audience === article.audience)
  const tour = tourStart(article)
  // Arrows point the way the text reads.
  const back = isRtl() ? <ArrowRightOutlined /> : <ArrowLeftOutlined />
  const forward = isRtl() ? <ArrowLeftOutlined /> : <ArrowRightOutlined />

  return (
    <Flex vertical gap={12}>
      <Breadcrumb
        className="esm-no-print"
        items={[{ title: <Link to="/help">{t('Help')}</Link> }, ...(section ? [{ title: t(section.title) }] : [])]}
      />
      <Flex justify="space-between" align="start" gap={12} wrap>
        <Flex vertical gap={4} style={{ flex: 1, minWidth: 0 }}>
          <Typography.Title level={3} style={{ margin: 0 }} dir="auto">
            {article.title}
          </Typography.Title>
          <Typography.Text type="secondary" dir="auto">
            {article.summary}
          </Typography.Text>
        </Flex>
        <Flex gap={8} wrap className="esm-no-print">
          {tour && (
            <Button type="primary" icon={<CompassOutlined />} onClick={() => void navigate(tour)}>
              {t('Show me on the page')}
            </Button>
          )}
          <Button icon={<PrinterOutlined />} onClick={() => window.print()}>
            {t('Print')}
          </Button>
        </Flex>
      </Flex>
      <Row gutter={[16, 16]}>
        <Col xs={24} xl={18}>
          <Card>
            <Markdown text={article.body} />
          </Card>
          <Flex justify="space-between" gap={8} wrap style={{ marginTop: 12 }} className="esm-no-print">
            {previous ? (
              <Button icon={back} onClick={() => void navigate(`/help/${previous.slug}`)}>
                {previous.title}
              </Button>
            ) : (
              <span />
            )}
            {next && (
              <Button icon={forward} iconPlacement="end" onClick={() => void navigate(`/help/${next.slug}`)}>
                {next.title}
              </Button>
            )}
          </Flex>
        </Col>
        <Col xs={0} xl={6}>
          <Contents body={article.body} />
        </Col>
      </Row>
    </Flex>
  )
}
