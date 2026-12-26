import { PrinterOutlined } from '@ant-design/icons'
import { Alert, Breadcrumb, Button, Card, Col, Flex, Row, Skeleton, Typography } from 'antd'
import { useEffect } from 'react'
import { Link, useParams } from 'react-router'

import { Contents } from '../../components/Contents'
import { Markdown } from '../../components/Markdown'
import { language, t } from '../../i18n'
import { CATEGORIES, findTrouble } from '../../troubleshooting/articles'
import { FoundCard, scanLabel, topicOf, useTrouble } from './shared'

/** One problem: where the last scans found it (with that cluster's commands and fix), then how to handle it. */
export function TroubleshootingEntryPage() {
  const { slug = '' } = useParams()
  const article = findTrouble(slug, language())
  const report = useTrouble()
  useEffect(() => {
    window.scrollTo?.(0, 0)
  }, [slug])

  if (!article) {
    return (
      <Flex vertical gap={12}>
        <Alert type="warning" showIcon title={t('This problem is not on the Troubleshooting page.')} />
        <Link to="/troubleshooting">{t('Troubleshooting')}</Link>
      </Flex>
    )
  }
  const topic = topicOf(report.data, slug)
  const category = CATEGORIES.find((c) => c.key === article.category)

  return (
    <Flex vertical gap={12}>
      <Breadcrumb
        className="esm-no-print"
        items={[{ title: <Link to="/troubleshooting">{t('Troubleshooting')}</Link> }, ...(category ? [{ title: t(category.title) }] : [])]}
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
        <Button className="esm-no-print" icon={<PrinterOutlined />} onClick={() => window.print()}>
          {t('Print')}
        </Button>
      </Flex>

      <Card size="small" title={t('On your clusters')} className="esm-no-print">
        {report.isPending ? (
          <Skeleton active paragraph={{ rows: 2 }} />
        ) : report.isError ? (
          <Alert type="error" showIcon title={t('Could not check the clusters')} description={String(report.error)} />
        ) : topic?.found.length ? (
          <Flex vertical gap={8}>
            {topic.found.map((found) => (
              <FoundCard key={`${found.cluster_id}:${found.rule}:${found.title}`} found={found} />
            ))}
          </Flex>
        ) : (
          <Alert
            type="success"
            showIcon
            title={t('Not found in the last scans of your clusters.')}
            description={topic ? t('What it looks at comes from the scan {scan}: scan a cluster for its state now.', { scan: scanLabel(topic.scan) }) : undefined}
          />
        )}
      </Card>

      <Row gutter={[16, 16]}>
        <Col xs={24} xl={18}>
          <Card>
            <Markdown text={article.body} />
          </Card>
        </Col>
        <Col xs={0} xl={6}>
          <Contents body={article.body} />
        </Col>
      </Row>
    </Flex>
  )
}
