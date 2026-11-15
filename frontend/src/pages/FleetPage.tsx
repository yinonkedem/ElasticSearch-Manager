import { useQuery } from '@tanstack/react-query'
import { Alert, Card, Col, Empty, Row, Skeleton, Tag, Typography } from 'antd'

import { api, unwrap, type Environment } from '../api/client'

export function FleetPage() {
  const environments = useQuery({
    queryKey: ['environments'],
    queryFn: async (): Promise<Environment[]> => unwrap(await api.GET('/api/environments')),
  })

  return (
    <>
      <Typography.Title level={2}>Fleet overview</Typography.Title>
      <Typography.Paragraph type="secondary">
        Every environment side by side. Cluster health, versions, capacity and activity appear here once
        clusters are registered.
      </Typography.Paragraph>
      {environments.isError && <Alert type="error" showIcon title={environments.error.message} />}
      {environments.isPending ? (
        <Skeleton active />
      ) : (
        <Row gutter={[16, 16]}>
          {environments.data?.map((env) => (
            <Col key={env.id} xs={24} md={12} xl={8}>
              <Card
                title={env.name}
                extra={env.is_production ? <Tag color="red">production</Tag> : <Tag>{env.slug}</Tag>}
              >
                <Empty description="No clusters registered yet" image={Empty.PRESENTED_IMAGE_SIMPLE} />
              </Card>
            </Col>
          ))}
        </Row>
      )}
    </>
  )
}
