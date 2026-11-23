import { ArrowDownOutlined, ArrowUpOutlined, PlusOutlined } from '@ant-design/icons'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, ColorPicker, Flex, Form, Input, Modal, Popconfirm, Space, Table, Typography } from 'antd'
import type { AggregationColor } from 'antd/es/color-picker/color'
import { useState } from 'react'

import { api, type PortalLink, unwrap } from '../../api/client'
import { t } from '../../i18n'
import { ColorDot, usePortalLinks } from '../../portal'

// The banner colors INSTALL.md suggests (production red, test orange, development blue), and a few more.
const COLORS = ['#b42318', '#b54708', '#175cd3', '#067647', '#6941c6', '#52514e']
const EXAMPLE = 'https://esm.prod.example.local'

interface LinkValues {
  name: string
  url: string
  color: string | null
}

/** An address the portal keeps (as the server checks it): http(s) and a host, no user name, ? or #. */
export function portalAddressOk(value: string): boolean {
  const address = value.trim()
  try {
    const url = new URL(address)
    return (
      (url.protocol === 'https:' || url.protocol === 'http:') &&
      !!url.hostname &&
      !url.username &&
      !url.password &&
      !url.search &&
      !url.hash &&
      !address.includes('?') &&
      !address.includes('#') &&
      !/\s/.test(address)
    )
  } catch {
    return false
  }
}

const sameAddress = (a: string, b: string) => a.trim().replace(/\/+$/, '').toLowerCase() === b.trim().replace(/\/+$/, '').toLowerCase()

/**
 * The portals of the other environments (Admin → Environments): links shown to everyone at the top of every page.
 * The portals never connect to each other; each keeps its own list.
 */
export function PortalLinks() {
  const queryClient = useQueryClient()
  const links = usePortalLinks()
  const list = links.data ?? []
  const [form] = Form.useForm<LinkValues>()
  const [editing, setEditing] = useState<number | 'new' | null>(null)
  const save = useMutation({
    mutationFn: async (next: PortalLink[]) => unwrap(await api.PUT('/api/system/portal-links', { body: { links: next } })),
    onSuccess: (saved) => {
      queryClient.setQueryData(['portal-links'], saved)
      setEditing(null)
    },
  })

  const open = (target: number | 'new') => {
    save.reset()
    form.resetFields()
    const link = target === 'new' ? undefined : list[target]
    form.setFieldsValue(link ? { name: link.name, url: link.url, color: link.color ?? null } : { name: '', url: 'https://', color: null })
    setEditing(target)
  }
  const submit = (values: LinkValues) => {
    const link: PortalLink = { name: values.name.trim(), url: values.url.trim(), color: values.color || null }
    save.mutate(typeof editing === 'number' ? list.map((old, n) => (n === editing ? link : old)) : [...list, link])
  }
  const move = (from: number, to: number) => {
    const next = [...list]
    const [moved] = next.splice(from, 1)
    if (!moved) return
    next.splice(to, 0, moved)
    save.mutate(next)
  }

  return (
    <>
      <Flex justify="space-between" align="baseline" style={{ marginTop: 32 }}>
        <Typography.Title level={3}>{t('Portals of the other environments')}</Typography.Title>
        <Button icon={<PlusOutlined />} onClick={() => open('new')}>
          {t('Add a portal')}
        </Button>
      </Flex>
      <Typography.Paragraph type="secondary">
        {t('Each environment has its own portal, and the portals never connect to each other. List the others here: everyone who signs in sees them at the top of every page, and a click opens that portal on the same kind of page, in a new tab.')}
      </Typography.Paragraph>
      <Typography.Paragraph type="secondary">
        {t('The same list can go in every portal, this one too: a portal leaves its own address out.')}
      </Typography.Paragraph>
      {save.isError && editing === null && <Alert type="error" showIcon title={save.error.message} style={{ marginBottom: 12 }} />}
      <Table<PortalLink>
        rowKey="url"
        loading={links.isPending || (save.isPending && editing === null)}
        dataSource={list}
        pagination={false}
        locale={{ emptyText: t('No other portals yet') }}
        columns={[
          {
            title: t('Name'),
            dataIndex: 'name',
            render: (name: string, link) => (
              <Space size={8}>
                <ColorDot color={link.color} />
                {name}
              </Space>
            ),
          },
          {
            title: t('Address'),
            dataIndex: 'url',
            render: (url: string) => (
              <Typography.Link href={url} target="_blank" rel="noopener noreferrer" dir="ltr">
                {url}
              </Typography.Link>
            ),
          },
          {
            title: '',
            key: 'actions',
            render: (_, link, n) => (
              <Space>
                <Button size="small" icon={<ArrowUpOutlined />} aria-label={t('Move up')} disabled={n === 0} onClick={() => move(n, n - 1)} />
                <Button
                  size="small"
                  icon={<ArrowDownOutlined />}
                  aria-label={t('Move down')}
                  disabled={n === list.length - 1}
                  onClick={() => move(n, n + 1)}
                />
                <Button size="small" onClick={() => open(n)}>
                  {t('Edit')}
                </Button>
                <Popconfirm
                  title={t('Remove the link to {name}?', { name: link.name })}
                  okText={t('Remove')}
                  okButtonProps={{ danger: true }}
                  onConfirm={() => save.mutate(list.filter((_, i) => i !== n))}
                >
                  <Button size="small" danger>
                    {t('Remove')}
                  </Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />
      <Modal
        open={editing !== null}
        title={editing === 'new' ? t('Add a portal') : t('Edit the link')}
        okText={t('Save')}
        cancelText={t('Cancel')}
        onCancel={() => setEditing(null)}
        onOk={() => form.submit()}
        confirmLoading={save.isPending}
        forceRender
      >
        {save.isError && <Alert type="error" showIcon title={save.error.message} style={{ marginBottom: 12 }} />}
        <Form<LinkValues> name="portal-link" form={form} layout="vertical" onFinish={submit}>
          <Form.Item
            label={t('Name')}
            name="name"
            rules={[{ required: true, whitespace: true, message: t('Give the portal a name, for example Production') }]}
          >
            <Input maxLength={40} placeholder={t('For example Production')} />
          </Form.Item>
          <Form.Item
            label={t('Address')}
            name="url"
            extra={t('The address people open that portal at.')}
            rules={[
              {
                validator: async (_, value: string | undefined) => {
                  if (!value || !portalAddressOk(value)) throw new Error(t('A web address, for example {example}', { example: EXAMPLE }))
                  if (list.some((link, n) => n !== editing && sameAddress(link.url, value))) throw new Error(t('This address is in the list already'))
                },
              },
            ]}
          >
            <Input maxLength={300} placeholder={EXAMPLE} dir="ltr" />
          </Form.Item>
          <Form.Item
            label={t('Color')}
            name="color"
            extra={t('That portal’s banner color (Helm portal.color), so the link looks like the portal it opens.')}
            getValueFromEvent={(color: AggregationColor) => (color.cleared ? null : color.toHexString())}
          >
            <ColorPicker allowClear disabledAlpha disabledFormat format="hex" showText presets={[{ label: t('Suggested'), colors: COLORS }]} />
          </Form.Item>
        </Form>
      </Modal>
    </>
  )
}
