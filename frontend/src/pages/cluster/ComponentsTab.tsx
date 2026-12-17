import { ReloadOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Card, Descriptions, Empty, Flex, Table, Tag, Tooltip, Typography } from 'antd'

import { api, type ClusterComponent, type ClusterComponents, type ComponentServer, type InferenceEndpoint, unwrap } from '../../api/client'
import { msg, t } from '../../i18n'
import { ago, count } from '../../utils/format'
import { useClusterScan } from './ScanBar'

type Components = ClusterComponents
type Server = ComponentServer
type Component = ClusterComponent
type Model = InferenceEndpoint

const KIND: Record<string, string> = {
  logstash: 'Logstash',
  beats: msg('A Beat'),
  filebeat: 'Filebeat',
  metricbeat: 'Metricbeat',
  auditbeat: 'Auditbeat',
  packetbeat: 'Packetbeat',
  heartbeat: 'Heartbeat',
  winlogbeat: 'Winlogbeat',
  kibana: 'Kibana',
  'elastic-agent': msg('Elastic Agent'),
}
const MODEL_KIND: Record<string, { label: string; color?: string }> = {
  llm: { label: msg('LLM'), color: 'purple' },
  embedding: { label: msg('Embeddings'), color: 'blue' },
  rerank: { label: msg('Reranking') },
  other: { label: msg('Other') },
}

function kindLabel(kind: string): string {
  return KIND[kind] ? t(KIND[kind]) : kind
}

function ComponentTag({ c }: { c: Component }) {
  const how = c.how === 'connects' ? t('connects to {nodes}', { nodes: c.detail ?? '?' }) : t('sends data')
  return (
    <Tooltip title={`${how} · ${t('last seen {when}', { when: ago(c.last) })}`}>
      <Tag color={c.how === 'connects' ? 'geekblue' : 'green'}>
        {kindLabel(c.kind)}
        {c.version ? ` ${c.version}` : ''}
      </Tag>
    </Tooltip>
  )
}

function Servers({ servers }: { servers: Server[] }) {
  return (
    <Table<Server>
      rowKey={(s) => `${s.name ?? ''}|${s.ip ?? ''}`}
      size="middle"
      pagination={false}
      dataSource={servers}
      scroll={{ x: 900 }}
      columns={[
        {
          title: t('Server'),
          key: 'server',
          render: (_, s) => (
            <Flex vertical>
              <Typography.Text strong>{s.name ?? s.ip}</Typography.Text>
              {s.name && s.ip && (
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {s.ip}
                </Typography.Text>
              )}
            </Flex>
          ),
        },
        {
          title: 'Elasticsearch',
          key: 'node',
          render: (_, s) =>
            s.node ? (
              <Tooltip title={s.node.roles.join(', ')}>
                <Tag color={s.node.left ? 'error' : undefined}>
                  {t('node {version}', { version: s.node.version ?? '?' })}
                  {s.node.left ? ` · ${t('left')}` : ''}
                </Tag>
              </Tooltip>
            ) : (
              <Typography.Text type="secondary">–</Typography.Text>
            ),
        },
        { title: t('Operating system'), key: 'os', render: (_, s) => s.os ?? <Typography.Text type="secondary">{t('unknown')}</Typography.Text> },
        {
          title: t('Also on it'),
          key: 'components',
          render: (_, s) =>
            s.components.length ? (
              <Flex wrap gap={4}>
                {s.components.map((c, i) => (
                  <ComponentTag key={i} c={c} />
                ))}
              </Flex>
            ) : (
              <Typography.Text type="secondary">{t('nothing seen')}</Typography.Text>
            ),
        },
      ]}
    />
  )
}

function Names({ names }: { names: Components['names'] }) {
  const beats = (names.beats ?? {}) as Record<string, string[]>
  const monitoring = (names.monitoring ?? []) as string[]
  return (
    <Descriptions
      size="small"
      column={{ xs: 1, md: 2 }}
      items={[
        {
          key: 'beats',
          label: t('Beats that write here'),
          children: Object.keys(beats).length
            ? Object.entries(beats)
                .map(([beat, versions]) => `${kindLabel(beat)} ${versions.join(', ')}`)
                .join(' · ')
            : t('none'),
        },
        {
          key: 'monitoring',
          label: t('Stack monitoring of'),
          children: monitoring.length ? monitoring.map((m) => (m === 'es' ? 'Elasticsearch' : kindLabel(m))).join(', ') : t('none'),
        },
        { key: 'logstash', label: t('Logstash indices (logstash-*)'), children: count(names.logstash_indices as number) },
        { key: 'agent', label: t('Elastic Agent data streams (logs-*, metrics-*)'), children: count(names.agent_streams as number) },
        { key: 'kibana', label: 'Kibana', children: names.kibana ? t('its indices are here') : t('not seen') },
        { key: 'fleet', label: 'Fleet', children: names.fleet ? t('its indices are here') : t('not seen') },
      ]}
    />
  )
}

function Models({ found }: { found: Components }) {
  const own = found.inference.filter((m) => !m.built_in)
  const builtIn = found.inference.filter((m) => m.built_in)
  return (
    <Flex vertical gap={12}>
      {own.length ? (
        <Table<Model>
          rowKey={(m) => m.id ?? ''}
          size="small"
          pagination={false}
          dataSource={own}
          columns={[
            { title: t('Endpoint'), dataIndex: 'id', render: (id: string) => <Typography.Text code>{id}</Typography.Text> },
            {
              title: t('Kind'),
              dataIndex: 'kind',
              render: (kind: string) => <Tag color={MODEL_KIND[kind]?.color}>{t(MODEL_KIND[kind]?.label ?? kind)}</Tag>,
            },
            { title: t('Service'), dataIndex: 'service' },
            { title: t('Model'), dataIndex: 'model', render: (m: string | null) => m ?? '–' },
            { title: t('Address'), dataIndex: 'url', render: (url: string | null) => (url ? <Typography.Text code>{url}</Typography.Text> : '–') },
          ]}
        />
      ) : (
        <Typography.Text type="secondary">{t('No LLM or model is connected to this cluster.')}</Typography.Text>
      )}
      {found.models.length > 0 && (
        <Descriptions
          size="small"
          title={t('Models loaded in the cluster')}
          column={{ xs: 1, md: 2 }}
          items={found.models.map((m) => ({
            key: m.id ?? '',
            label: m.id,
            children: m.allocations ? t('{state}, {count} allocations', { state: m.state, count: m.allocations }) : m.state,
          }))}
        />
      )}
      {builtIn.length > 0 && (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {t("Elasticsearch's own endpoints, there in every cluster: {endpoints}", { endpoints: builtIn.map((m) => m.id).join(', ') })}
        </Typography.Text>
      )}
    </Flex>
  )
}

/** What else works with the cluster, from its last Components scan. */
export function ComponentsTab({ clusterId }: { clusterId: number }) {
  const { open, start, starting } = useClusterScan(clusterId)
  const query = useQuery({
    queryKey: ['components', clusterId],
    queryFn: async (): Promise<Components> =>
      unwrap(await api.GET('/api/clusters/{cluster_id}/components', { params: { path: { cluster_id: clusterId } } })),
  })
  const found = query.data
  if (!found) return <Card loading />
  const errors = found.errors as Record<string, { status?: number; reason?: string }>
  return (
    <Flex vertical gap={16}>
      <Flex justify="space-between" align="center" wrap gap={8}>
        <Typography.Text type="secondary">
          {found.scanned_at ? t('Components scanned {when}.', { when: ago(found.scanned_at) }) : t('Not scanned yet: the servers below are the nodes only.')}
        </Typography.Text>
        <Button icon={<ReloadOutlined />} loading={open || starting} onClick={() => start(['nodes', 'components'])}>
          {t('Scan nodes and components')}
        </Button>
      </Flex>
      {found.scanned_at && !found.activity_ok && (
        <Alert
          type="info"
          showIcon
          title={t('Which servers send data with which Beat is not shown')}
          description={t(
            "The portal's account may not count the Beats data. Servers that send through Logstash are seen only this way. To show them, add the optional role esm_components_reader (cluster setup, section 8): it reads only the host, OS and Beat fields, never the logs.",
          )}
        />
      )}
      <Card size="small" title={t('Servers')}>
        <Servers servers={found.servers} />
        <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginTop: 8, marginBottom: 0 }}>
          {t(
            'From the Elasticsearch API only: the portal does not log in to the servers. Programs that connected to a node in the last minutes are found by address; Beats in the data of the last hour by host name. A Beat that is installed but sends nothing is not seen.',
          )}
        </Typography.Paragraph>
      </Card>
      <Card size="small" title={t('LLMs and models')}>
        {errors.inference && errors.inference.status !== 404 ? (
          <Typography.Text type="secondary">{t('Could not read the inference endpoints: {reason}', { reason: errors.inference.reason ?? '' })}</Typography.Text>
        ) : (
          <Models found={found} />
        )}
        {errors.models && (
          <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginTop: 8, marginBottom: 0 }}>
            {errors.models.status === 400 ? t('Machine learning is off or not licensed on this cluster.') : t('Could not read the models: {reason}', { reason: errors.models.reason ?? '' })}
          </Typography.Paragraph>
        )}
      </Card>
      {found.scanned_at && (
        <Card size="small" title={t('What the index names show')}>
          <Names names={found.names} />
        </Card>
      )}
      {found.other_connections.length > 0 && (
        <Card size="small" title={t('Other programs that connect')}>
          <Table
            rowKey={(c) => `${c.ip}|${c.agent}`}
            size="small"
            pagination={false}
            dataSource={found.other_connections}
            columns={[
              { title: t('Address'), dataIndex: 'ip' },
              { title: t('Program'), dataIndex: 'agent', render: (a: string) => <Typography.Text code>{a || '?'}</Typography.Text> },
              { title: t('Nodes'), dataIndex: 'nodes', render: (n: string[]) => n.join(', ') },
              { title: t('Requests'), dataIndex: 'requests', align: 'right', render: (n: number) => count(n) },
              { title: t('Last seen'), dataIndex: 'last', render: (l: string | null) => ago(l) },
            ]}
          />
        </Card>
      )}
      {!found.scanned_at && <Empty description={t('Press Components (or Scan nodes and components) to see what else works with this cluster.')} />}
    </Flex>
  )
}
