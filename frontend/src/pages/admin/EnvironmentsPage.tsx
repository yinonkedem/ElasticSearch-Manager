import { PlusOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Flex, Form, Input, InputNumber, Modal, Popconfirm, Space, Switch, Table, Tag, Typography } from 'antd'
import { useState } from 'react'

import { api, type Environment, unwrap } from '../../api/client'
import { t } from '../../i18n'
import { PortalLinks } from './PortalLinks'

interface EnvValues {
  slug: string
  name: string
  is_production: boolean
  sort_order: number
}

export function EnvironmentsPage() {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [form] = Form.useForm<EnvValues>()
  const [editing, setEditing] = useState<Environment | 'new' | null>(null)
  const environments = useQuery({
    queryKey: ['environments'],
    queryFn: async (): Promise<Environment[]> => unwrap(await api.GET('/api/environments')),
  })
  const refresh = async () => {
    await queryClient.invalidateQueries({ queryKey: ['environments'] })
    await queryClient.invalidateQueries({ queryKey: ['fleet'] })
  }
  const save = useMutation({
    mutationFn: async (values: EnvValues) =>
      editing && editing !== 'new'
        ? unwrap(
            await api.PATCH('/api/admin/environments/{env_id}', {
              params: { path: { env_id: editing.id } },
              body: { name: values.name, is_production: values.is_production, sort_order: values.sort_order },
            }),
          )
        : unwrap(await api.POST('/api/admin/environments', { body: values })),
    onSuccess: async () => {
      setEditing(null)
      await refresh()
    },
  })
  const remove = useMutation({
    mutationFn: async (id: number) =>
      unwrap(await api.DELETE('/api/admin/environments/{env_id}', { params: { path: { env_id: id } } })),
    onSuccess: refresh,
    onError: (err) => message.error(err.message),
  })

  function open(target: Environment | 'new') {
    save.reset()
    form.resetFields()
    form.setFieldsValue(target === 'new' ? { is_production: false, sort_order: 100 } : target)
    setEditing(target)
  }

  return (
    <>
      <Flex justify="space-between" align="baseline">
        <Typography.Title level={2}>{t('Environments')}</Typography.Title>
        <Button type="primary" icon={<PlusOutlined />} onClick={() => open('new')}>{t('Add environment')}</Button>
      </Flex>
      <Typography.Paragraph type="secondary">{t('Stages your clusters belong to. The fleet overview shows them in this order.')}</Typography.Paragraph>
      <Table<Environment>
        rowKey="id"
        loading={environments.isPending}
        dataSource={environments.data}
        pagination={false}
        columns={[
          { title: t('Name'), dataIndex: 'name' },
          { title: t('Short name'), dataIndex: 'slug', render: (s: string) => <Typography.Text code>{s}</Typography.Text> },
          { title: t('Production'), dataIndex: 'is_production', render: (p: boolean) => (p ? <Tag color="red">{t('production')}</Tag> : t('no')) },
          { title: t('Order'), dataIndex: 'sort_order' },
          {
            title: '',
            key: 'actions',
            render: (_, env) => (
              <Space>
                <Button size="small" onClick={() => open(env)}>{t('Edit')}</Button>
                <Popconfirm title={t('Delete {name}?', { name: env.name })} okButtonProps={{ danger: true }} onConfirm={() => remove.mutate(env.id)}>
                  <Button size="small" danger>{t('Delete')}</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />
      <Modal
        open={editing !== null}
        title={editing === 'new' ? t('Add environment') : t('Edit environment')}
        onCancel={() => setEditing(null)}
        onOk={() => form.submit()}
        confirmLoading={save.isPending}
        forceRender
      >
        {save.isError && <Alert type="error" showIcon title={save.error.message} style={{ marginBottom: 12 }} />}
        <Form<EnvValues> form={form} layout="vertical" onFinish={(values) => save.mutate(values)}>
          <Form.Item label={t('Name')} name="name" rules={[{ required: true }]}>
            <Input placeholder={t('Staging')} />
          </Form.Item>
          <Form.Item label={t('Short name')} name="slug" rules={[{ required: true, pattern: /^[a-z0-9][a-z0-9-]{0,31}$/, message: t('Lowercase letters, digits and dashes') }]}>
            <Input disabled={editing !== 'new'} placeholder={t('staging')} />
          </Form.Item>
          <Flex gap={24}>
            <Form.Item label={t('Production')} name="is_production" valuePropName="checked">
              <Switch />
            </Form.Item>
            <Form.Item label={t('Order')} name="sort_order">
              <InputNumber min={0} max={1000} />
            </Form.Item>
          </Flex>
        </Form>
      </Modal>
      <PortalLinks />
    </>
  )
}
