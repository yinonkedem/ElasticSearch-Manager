import { PlusOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Drawer, Flex, Form, Input, Popconfirm, Select, Space, Switch, Table, Tag, Tooltip, Typography } from 'antd'
import { useState } from 'react'
import { Link } from 'react-router'

import { api, type ClusterAdmin, type ConnectionCheck, type Environment, unwrap } from '../../api/client'
import { CollectionTag } from '../../components/StatusTags'
import { usePortal } from '../../portal'
import { ago } from '../../utils/format'
import { type ConnectionValues, ConnectionFields, connectionPayload, TestResult } from './ConnectionForm'
import { t, tx } from '../../i18n'

interface ClusterValues extends ConnectionValues {
  environment_id: number
  name: string
  slug: string
  kibana_url?: string
  enabled: boolean
}

const slugify = (name: string) =>
  name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 63)

function ClusterForm({ cluster, environments, onDone }: { cluster: ClusterAdmin | null; environments: Environment[]; onDone: () => void }) {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [form] = Form.useForm<ClusterValues>()
  const [slugTouched, setSlugTouched] = useState(Boolean(cluster))
  const [test, setTest] = useState<ConnectionCheck | null>(null)
  const portalEnvironment = usePortal().data?.environment
  const defaultEnvironment = environments.find((e) => e.slug === portalEnvironment)?.id

  const testConnection = useMutation({
    mutationFn: async () => {
      const values = await form.validateFields(['hosts', 'auth_type', 'username', 'password', 'api_key', 'ca_pem', 'tls_mode'])
      return unwrap(
        await api.POST('/api/admin/clusters/test', {
          body: { ...connectionPayload(values as ConnectionValues), cluster_id: cluster?.id ?? null },
        }),
      ) as unknown as ConnectionCheck
    },
    onSuccess: setTest,
    onError: (err) => message.error(err.message),
  })

  const save = useMutation({
    mutationFn: async (values: ClusterValues) => {
      const body = {
        ...connectionPayload(values),
        environment_id: values.environment_id,
        name: values.name,
        kibana_url: values.kibana_url || null,
        enabled: values.enabled,
      }
      if (cluster) {
        return unwrap(
          await api.PATCH('/api/admin/clusters/{cluster_id}', {
            params: { path: { cluster_id: cluster.id } },
            body: { ...body, clear_ca: false },
          }),
        )
      }
      return unwrap(await api.POST('/api/admin/clusters', { body: { ...body, slug: values.slug } }))
    },
    onSuccess: async () => {
      message.success(cluster ? t('Cluster updated') : t('Cluster added. The first collection starts within a minute.'))
      await queryClient.invalidateQueries({ queryKey: ['admin-clusters'] })
      await queryClient.invalidateQueries({ queryKey: ['fleet'] })
      onDone()
    },
  })

  return (
    <Form<ClusterValues>
      form={form}
      layout="vertical"
      requiredMark="optional"
      initialValues={
        cluster
          ? { environment_id: cluster.environment_id, name: cluster.name, slug: cluster.slug, hosts: cluster.hosts,
              auth_type: cluster.auth_type as ConnectionValues['auth_type'], username: cluster.username ?? undefined,
              tls_mode: cluster.tls_mode as ConnectionValues['tls_mode'], kibana_url: cluster.kibana_url ?? undefined,
              enabled: cluster.enabled }
          : { auth_type: 'basic', tls_mode: 'strict', enabled: true, hosts: [], username: 'esm-monitor',
              environment_id: defaultEnvironment }
      }
      onValuesChange={(changed: Partial<ClusterValues>) => {
        if (changed.name !== undefined && !slugTouched) form.setFieldValue('slug', slugify(changed.name))
        if (changed.slug !== undefined) setSlugTouched(true)
        setTest(null)
      }}
      onFinish={(values) => save.mutate(values)}
    >
      <Flex gap={12}>
        <Form.Item label={t('Name')} name="name" style={{ flex: 2 }} rules={[{ required: true, message: t('Name the cluster') }]}>
          <Input placeholder={t('Prod A (payments)')} />
        </Form.Item>
        <Form.Item label={t('Environment')} name="environment_id" style={{ flex: 1 }} rules={[{ required: true, message: t('Pick one') }]}>
          <Select options={environments.map((e) => ({ value: e.id, label: e.name }))} />
        </Form.Item>
      </Flex>
      <Form.Item
        label={t('Short name')}
        name="slug"
        extra={t('Lowercase letters, digits and dashes. Cannot be changed later.')}
        rules={[{ required: true, pattern: /^[a-z0-9][a-z0-9-]{0,62}$/, message: t('Lowercase letters, digits and dashes') }]}
      >
        <Input disabled={Boolean(cluster)} />
      </Form.Item>
      <ConnectionFields storedSecret={Boolean(cluster?.has_secret)} storedCa={Boolean(cluster?.has_ca)} />
      <Form.Item label={t('Kibana URL (optional, for links)')} name="kibana_url">
        <Input placeholder={t('https://kibana.example.local:5601')} />
      </Form.Item>
      <Form.Item label={t('Collect this cluster')} name="enabled" valuePropName="checked">
        <Switch />
      </Form.Item>
      {save.isError && <Alert type="error" showIcon title={save.error.message} style={{ marginBottom: 12 }} />}
      <Flex vertical gap={12}>
        <Space>
          <Button onClick={() => testConnection.mutate()} loading={testConnection.isPending}>{t('Test connection')}</Button>
          <Button type="primary" htmlType="submit" loading={save.isPending}>
            {cluster ? t('Save changes') : t('Add cluster')}
          </Button>
        </Space>
        <TestResult result={test} />
      </Flex>
    </Form>
  )
}

export function ClustersPage() {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState<ClusterAdmin | 'new' | null>(null)
  const clusters = useQuery({
    queryKey: ['admin-clusters'],
    queryFn: async (): Promise<ClusterAdmin[]> => unwrap(await api.GET('/api/admin/clusters')),
    refetchInterval: 15_000,
  })
  const environments = useQuery({
    queryKey: ['environments'],
    queryFn: async (): Promise<Environment[]> => unwrap(await api.GET('/api/environments')),
  })
  const remove = useMutation({
    mutationFn: async (id: number) =>
      unwrap(await api.DELETE('/api/admin/clusters/{cluster_id}', { params: { path: { cluster_id: id } } })),
    onSuccess: async () => {
      message.success(t('Cluster removed with all its collected data'))
      await queryClient.invalidateQueries({ queryKey: ['admin-clusters'] })
    },
    onError: (err) => message.error(err.message),
  })

  return (
    <>
      <Flex justify="space-between" align="baseline">
        <Typography.Title level={2}>{t('Clusters')}</Typography.Title>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing('new')}>{t('Add cluster')}</Button>
      </Flex>
      <Typography.Paragraph type="secondary">
        {tx('The clusters ES Manager collects. Use a read-only account: {role} (see the setup guide in the installation bundle).', {
          role: <Typography.Text code>esm_monitor</Typography.Text>,
        })}
      </Typography.Paragraph>
      <Table<ClusterAdmin>
        rowKey="id"
        loading={clusters.isPending}
        dataSource={clusters.data}
        pagination={false}
        locale={{ emptyText: t('No clusters yet. Add your first cluster.') }}
        columns={[
          {
            title: t('Cluster'),
            key: 'name',
            render: (_, c) => (
              <Flex vertical>
                <Link to={`/clusters/${c.id}`}>{c.name}</Link>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>{c.slug}</Typography.Text>
              </Flex>
            ),
          },
          { title: t('Environment'), dataIndex: 'environment', render: (e: string) => <Tag>{e}</Tag> },
          {
            title: t('Nodes'),
            dataIndex: 'hosts',
            render: (hosts: string[]) => (
              <Flex vertical>
                {hosts.map((h) => (
                  <Typography.Text key={h} style={{ fontSize: 12 }}>{h}</Typography.Text>
                ))}
              </Flex>
            ),
          },
          {
            title: t('Status'),
            key: 'status',
            render: (_, c) =>
              !c.enabled ? (
                <Tag>{t('paused')}</Tag>
              ) : c.status === 'ok' ? (
                <Tag color="success">{t('collecting')}</Tag>
              ) : (
                <CollectionTag status={c.status} message={c.status_message} />
              ),
          },
          { title: t('Version'), dataIndex: 'version' },
          {
            title: t('Account'),
            key: 'account',
            render: (_, c) => (
              <Flex gap={6} align="center" wrap>
                {c.username ?? (c.auth_type === 'api_key' ? t('API key') : '–')}
                {c.has_sample_account && (
                  <Tooltip title={t('An account that may read documents is saved for the sample document viewer')}>
                    <Tag>{t('+ sample reader')}</Tag>
                  </Tooltip>
                )}
              </Flex>
            ),
          },
          {
            title: 'TLS',
            dataIndex: 'tls_mode',
            render: (mode: string) => <Tag color={mode === 'insecure' ? 'error' : undefined}>{mode}</Tag>,
          },
          { title: t('Last collected'), dataIndex: 'last_seen_at', render: (v: string) => ago(v) },
          {
            title: '',
            key: 'actions',
            render: (_, c) => (
              <Space>
                <Button size="small" onClick={() => setEditing(c)}>{t('Edit')}</Button>
                <Popconfirm
                  title={t('Remove {name}?', { name: c.name })}
                  description={t('This deletes everything collected about it (the cluster itself is not touched).')}
                  okText={t('Remove')}
                  okButtonProps={{ danger: true }}
                  onConfirm={() => remove.mutate(c.id)}
                >
                  <Button size="small" danger>{t('Remove')}</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />
      <Drawer
        open={editing !== null}
        onClose={() => setEditing(null)}
        size="large"
        destroyOnHidden
        title={editing === 'new' ? t('Add a cluster') : editing ? t('Edit {name}', { name: editing.name }) : ''}
      >
        {editing !== null && environments.data && (
          <ClusterForm cluster={editing === 'new' ? null : editing} environments={environments.data} onDone={() => setEditing(null)} />
        )}
      </Drawer>
    </>
  )
}
