import { ArrowRightOutlined, PlusOutlined, WarningFilled } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Card, Col, Empty, Flex, Row, Skeleton, Tag, Tooltip, Typography } from 'antd'
import { Link, useNavigate } from 'react-router'

import { api, type ClusterCard, type EnvironmentFleet, unwrap } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { DiskMeter, HeapMeter } from '../components/Meter'
import { CollectionTag, HealthTag } from '../components/StatusTags'
import { STATUS } from '../theme/viz'
import { ago, bytes, count, dateTime, daysUntil, rate } from '../utils/format'
import { isRtl, t } from '../i18n'

function Figure({ label, value, alert }: { label: string; value: string; alert?: boolean }) {
  return (
    <div>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        {label}
      </Typography.Text>
      <div style={{ fontSize: 18, fontWeight: 600, lineHeight: 1.3 }}>
        {alert && <WarningFilled style={{ color: STATUS.critical, marginInlineEnd: 4, fontSize: 14 }} aria-label={t('needs attention')} />}
        {value}
      </div>
    </div>
  )
}

function LicenseNote({ cluster }: { cluster: ClusterCard }) {
  if (!cluster.license_type) return null
  const days = daysUntil(cluster.license_expires_at)
  const expiring = days != null && days < 30 && cluster.license_type !== 'basic'
  return (
    <Tooltip title={cluster.license_expires_at ? t('Expires {date}', { date: dateTime(cluster.license_expires_at) }) : undefined}>
      <Tag color={expiring ? 'warning' : undefined} icon={expiring ? <WarningFilled /> : undefined}>
        {cluster.license_type}
        {expiring ? ` · ${t('expires in {days} d', { days })}` : ''}
      </Tag>
    </Tooltip>
  )
}

function ClusterTile({ cluster }: { cluster: ClusterCard }) {
  const navigate = useNavigate()
  const unassigned = cluster.unassigned_shards ?? 0
  return (
    <Card
      hoverable
      onClick={() => navigate(`/clusters/${cluster.id}`)}
      title={
        <Flex gap={8} align="center" wrap>
          <span>{cluster.name}</span>
          <HealthTag health={cluster.health} />
        </Flex>
      }
      extra={<Typography.Text type="secondary">{cluster.version ?? ''}</Typography.Text>}
    >
      <Flex vertical gap={14}>
        {cluster.status !== 'ok' && <CollectionTag status={cluster.status} message={cluster.status_message} />}
        <Row gutter={[12, 12]}>
          <Col xs={12} sm={8}>
            <Figure label={t('Nodes')} value={cluster.nodes == null ? '–' : `${cluster.nodes}`} />
          </Col>
          <Col xs={12} sm={8}>
            <Figure label={t('Indices')} value={count(cluster.indices)} />
          </Col>
          <Col xs={12} sm={8}>
            <Figure label={t('Size')} value={bytes(cluster.store_bytes)} />
          </Col>
          <Col xs={12} sm={8}>
            <Figure label={t('Documents')} value={count(cluster.docs)} />
          </Col>
          <Col xs={12} sm={8}>
            <Figure label={t('Unassigned shards')} value={count(unassigned)} alert={unassigned > 0} />
          </Col>
          <Col xs={12} sm={8}>
            <Figure label={t('Indexing')} value={rate(cluster.indexing_rate)} />
          </Col>
        </Row>
        <Row gutter={12}>
          <Col span={12}>
            <DiskMeter value={cluster.disk_pct_max} />
          </Col>
          <Col span={12}>
            <HeapMeter value={cluster.heap_pct_max} />
          </Col>
        </Row>
        <Flex justify="space-between" align="center" wrap gap={8}>
          <LicenseNote cluster={cluster} />
          <Typography.Text type="secondary" style={{ fontSize: 12, whiteSpace: 'nowrap' }}>{t('updated {last_seen_at}', { last_seen_at: ago(cluster.last_seen_at) })}
          </Typography.Text>
        </Flex>
      </Flex>
    </Card>
  )
}

function attention(cluster: ClusterCard): boolean {
  return cluster.status !== 'ok' || cluster.health !== 'green' || (cluster.disk_pct_max ?? 0) >= 85
}

export function FleetPage() {
  const { hasRole } = useAuth()
  const fleet = useQuery({
    queryKey: ['fleet'],
    queryFn: async (): Promise<EnvironmentFleet[]> => unwrap(await api.GET('/api/fleet')),
    refetchInterval: 30_000,
  })
  const clusters = fleet.data?.flatMap((env) => env.clusters) ?? []
  const troubled = clusters.filter(attention).length
  // A portal usually serves one environment: only environments that have clusters are shown.
  const environments = fleet.data?.filter((env) => env.clusters.length > 0) ?? []

  return (
    <>
      <Typography.Title level={2}>{t('Fleet overview')}</Typography.Title>
      <Typography.Paragraph type="secondary">
        {clusters.length === 0
          ? t('Health, capacity and versions of every cluster this portal manages.')
          : [
              clusters.length === 1 ? t('1 cluster') : t('{count} clusters', { count: clusters.length }),
              troubled ? t('{count} need attention', { count: troubled }) : t('all healthy'),
              t('refreshes every 30 seconds'),
            ].join(' · ')}
      </Typography.Paragraph>
      {fleet.isError && <Alert type="error" showIcon title={fleet.error.message} />}
      {fleet.isPending ? (
        <Skeleton active />
      ) : clusters.length === 0 ? (
        <Card>
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('No clusters registered yet')}>
            {hasRole('admin') && (
              <Link to="/admin/clusters">
                <Button type="primary" icon={<PlusOutlined />}>{t('Add the first cluster')}</Button>
              </Link>
            )}
          </Empty>
        </Card>
      ) : (
        <Flex vertical gap={28}>
          {environments.map((env) => (
            <section key={env.id}>
              <Flex align="center" gap={8} wrap style={{ marginBottom: 12 }}>
                <Typography.Title level={4} style={{ margin: 0 }}>
                  {env.name}
                </Typography.Title>
                {env.is_production && <Tag color="red">{t('production')}</Tag>}
                <Typography.Text type="secondary">
                  {env.clusters.length === 1 ? t('1 cluster') : t('{count} clusters', { count: env.clusters.length })}
                </Typography.Text>
              </Flex>
              <Row gutter={[16, 16]}>
                {env.clusters.map((cluster) => (
                  <Col key={cluster.id} xs={24} md={12} xxl={8}>
                    <ClusterTile cluster={cluster} />
                  </Col>
                ))}
              </Row>
            </section>
          ))}
          {clusters.length > 0 && (
            <Link to="/catalog">
              {t('Browse every index pattern in the data catalog')} <ArrowRightOutlined rotate={isRtl() ? 180 : 0} />
            </Link>
          )}
        </Flex>
      )}
    </>
  )
}
