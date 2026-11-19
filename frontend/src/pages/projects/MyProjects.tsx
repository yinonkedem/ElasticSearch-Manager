import { CompassOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Card, Col, Empty, Flex, Row, Skeleton, Typography } from 'antd'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router'

import { api, type Project, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { ClassificationTag, CriticalityTag } from '../../components/ProjectTags'
import { bytes, count, rate } from '../../utils/format'
import { t } from '../../i18n'

const WELCOME_HIDDEN = 'esm.welcome.hidden'

/** For people new to the portal: the tour and the first help article, until they close it. */
function Welcome() {
  const navigate = useNavigate()
  const [hidden, setHidden] = useState(() => {
    try {
      return localStorage.getItem(WELCOME_HIDDEN) === '1'
    } catch {
      return false
    }
  })
  if (hidden) return null
  const close = () => {
    try {
      localStorage.setItem(WELCOME_HIDDEN, '1')
    } catch {
      // storage blocked: it shows again next time
    }
    setHidden(true)
  }
  return (
    <Alert
      type="info"
      showIcon
      closable={{ onClose: close, 'aria-label': t('Close') }}
      style={{ marginBottom: 16 }}
      title={t('New to ES Manager?')}
      description={
        <Flex gap={12} wrap align="center">
          <span>{t('A one-minute tour shows where everything is, and the help explains every page.')}</span>
          <Button size="small" type="primary" icon={<CompassOutlined />} onClick={() => void navigate('/?tour=welcome')}>
            {t('Take the tour')}
          </Button>
          <Link to="/help/getting-started">{t('Getting started')}</Link>
        </Flex>
      }
    />
  )
}

/** A developer's start page: the projects they belong to. */
export function MyProjects() {
  const { user } = useAuth()
  const projects = useQuery({
    queryKey: ['my-projects'],
    queryFn: async (): Promise<Project[]> => unwrap(await api.GET('/api/me/projects')),
  })
  return (
    <>
      <Typography.Title level={2}>{t('My projects')}</Typography.Title>
      <Typography.Paragraph type="secondary">{t('The index patterns your team owns: their fields, history, size and the changes made to them.')}</Typography.Paragraph>
      <Welcome />
      {projects.isError && <Alert type="error" showIcon title={projects.error.message} />}
      {projects.isPending ? (
        <Skeleton active />
      ) : !projects.data?.length ? (
        <Card>
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={t("{value}, you are not in any project yet. Ask your DBA team to add you to your team's project.", { value: user?.display_name || user?.username })}
          />
        </Card>
      ) : (
        <Row gutter={[16, 16]}>
          {projects.data.map((p) => (
            <Col key={p.id} xs={24} md={12} xxl={8}>
              <Link to={`/projects/${p.id}`}>
                <Card hoverable title={p.name} extra={<Typography.Text code>{p.slug}</Typography.Text>}>
                  <Flex vertical gap={8}>
                    <Flex gap={4} wrap>
                      <CriticalityTag value={p.criticality} />
                      <ClassificationTag value={p.classification} />
                    </Flex>
                    <Typography.Text>
                      {t('{patterns} index pattern(s) · {indices} indices · {docs} documents · {store_bytes}', { patterns: count(p.patterns), indices: count(p.indices), docs: count(p.docs), store_bytes: bytes(p.store_bytes) })}
                    </Typography.Text>
                    <Typography.Text type="secondary">{t('indexing {indexing_rate} · search {search_rate}', { indexing_rate: rate(p.indexing_rate), search_rate: rate(p.search_rate) })}</Typography.Text>
                  </Flex>
                </Card>
              </Link>
            </Col>
          ))}
        </Row>
      )}
    </>
  )
}
