import { useQuery } from '@tanstack/react-query'
import { Alert, Card, Col, Empty, Flex, Row, Skeleton, Typography } from 'antd'
import { Link } from 'react-router'

import { api, type Project, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { ClassificationTag, CriticalityTag } from '../../components/ProjectTags'
import { bytes, count, rate } from '../../utils/format'

/** A developer's start page: the projects they belong to. */
export function MyProjects() {
  const { user } = useAuth()
  const projects = useQuery({
    queryKey: ['my-projects'],
    queryFn: async (): Promise<Project[]> => unwrap(await api.GET('/api/me/projects')),
  })
  return (
    <>
      <Typography.Title level={2}>My projects</Typography.Title>
      <Typography.Paragraph type="secondary">
        The index patterns your team owns: their fields, history, size and the changes made to them.
      </Typography.Paragraph>
      {projects.isError && <Alert type="error" showIcon title={projects.error.message} />}
      {projects.isPending ? (
        <Skeleton active />
      ) : !projects.data?.length ? (
        <Card>
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={`${user?.display_name || user?.username}, you are not in any project yet. Ask your DBA team to add you to your team's project.`}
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
                      {count(p.patterns)} index pattern(s) · {count(p.indices)} indices · {count(p.docs)} documents ·{' '}
                      {bytes(p.store_bytes)}
                    </Typography.Text>
                    <Typography.Text type="secondary">indexing {rate(p.indexing_rate)} · search {rate(p.search_rate)}</Typography.Text>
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
