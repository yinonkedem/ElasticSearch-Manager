import { SendOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Card, Flex, Form, Input, InputNumber, Select, Skeleton, Switch, Typography } from 'antd'
import { useEffect } from 'react'

import { api, unwrap } from '../../api/client'
import { type Language, LANGUAGE_NAMES, LANGUAGES, t, tx } from '../../i18n'

interface Values {
  enabled: boolean
  min_severity: 'info' | 'warning' | 'critical'
  portal_url?: string
  language: Language
  webhook: { enabled: boolean; url?: string }
  email: {
    enabled: boolean
    host?: string
    port: number
    security: 'none' | 'starttls' | 'tls'
    username?: string
    password?: string
    sender?: string
    recipients: string[]
  }
}

interface Stored {
  enabled: boolean
  min_severity: Values['min_severity']
  portal_url: string | null
  language?: Language
  webhook: { enabled: boolean; has_url: boolean }
  email: Partial<Values['email']> & { has_password?: boolean }
}

/** Admin: telling the DBA team about new advisor findings. */
export function NotificationsPage() {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [form] = Form.useForm<Values>()
  const stored = useQuery({
    queryKey: ['notifications'],
    queryFn: async () => unwrap(await api.GET('/api/admin/notifications')) as unknown as Stored,
  })
  useEffect(() => {
    const s = stored.data
    if (!s) return
    form.setFieldsValue({
      enabled: s.enabled,
      min_severity: s.min_severity,
      portal_url: s.portal_url ?? undefined,
      language: s.language ?? 'en',
      webhook: { enabled: s.webhook.enabled },
      email: {
        enabled: s.email.enabled ?? false,
        host: s.email.host,
        port: s.email.port ?? 25,
        security: s.email.security ?? 'starttls',
        username: s.email.username,
        sender: s.email.sender,
        recipients: s.email.recipients ?? [],
      },
    })
  }, [stored.data, form])
  const save = useMutation({
    mutationFn: async (values: Values) => unwrap(await api.PUT('/api/admin/notifications', { body: values })),
    onSuccess: () => {
      void message.success(t('Saved'))
      void queryClient.invalidateQueries({ queryKey: ['notifications'] })
    },
  })
  const test = useMutation({
    mutationFn: async (channel: 'webhook' | 'email') =>
      unwrap(await api.POST('/api/admin/notifications/test', { body: { channel } })),
    onSuccess: (result) =>
      result.ok ? void message.success(t('Sent: check that it arrived')) : void message.error(String(result.error)),
  })
  if (stored.isPending) return <Skeleton active />
  const s = stored.data

  return (
    <>
      <Typography.Title level={2}>{t('Notifications')}</Typography.Title>
      <Typography.Paragraph type="secondary" style={{ maxWidth: 860 }}>{t('After each advisor check (Check now on the Advisor page; also every 15 minutes when the portal reads the clusters by itself), ES Manager sends one message with the findings that are new, back again, or more severe. Nobody is told twice about the same finding. Both channels are optional.')}</Typography.Paragraph>
      <Form
        form={form}
        layout="vertical"
        style={{ maxWidth: 760 }}
        initialValues={{ enabled: false, min_severity: 'warning', language: 'en', webhook: { enabled: false }, email: { enabled: false, port: 25, security: 'starttls', recipients: [] } }}
        onFinish={(values) => save.mutate(values)}
      >
        <Flex gap={16} wrap>
          <Form.Item label={t('Send notifications')} name="enabled" valuePropName="checked">
            <Switch />
          </Form.Item>
          <Form.Item label={t('From severity')} name="min_severity" style={{ minWidth: 180 }}>
            <Select
              options={[
                { value: 'critical', label: t('Critical only') },
                { value: 'warning', label: t('Warning and critical') },
                { value: 'info', label: t('Everything') },
              ]}
            />
          </Form.Item>
          <Form.Item
            label={t('Language of the messages')}
            name="language"
            tooltip={t('The whole team reads one channel: its messages come in one language.')}
            style={{ minWidth: 160 }}
          >
            <Select
              options={LANGUAGES.map((value) => ({ value, label: <span lang={value}>{LANGUAGE_NAMES[value]}</span> }))}
            />
          </Form.Item>
          <Form.Item
            label={t("This portal's address (for links)")}
            name="portal_url"
            style={{ flex: 1, minWidth: 260 }}
          >
            <Input placeholder={t('https://esm.prod.example.local')} />
          </Form.Item>
        </Flex>
        <Card size="small" title={t('Webhook (Mattermost, Slack, Rocket.Chat…)')} style={{ marginBottom: 16 }}>
          <Typography.Paragraph type="secondary">
            {tx('A POST with JSON: {body}. The address is stored encrypted and not shown again.', {
              body: <Typography.Text code>{'{"text": …, "findings": […]}'}</Typography.Text>,
            })}
          </Typography.Paragraph>
          <Flex gap={16} wrap align="end">
            <Form.Item label={t('On')} name={['webhook', 'enabled']} valuePropName="checked">
              <Switch />
            </Form.Item>
            <Form.Item label={t('Address')} name={['webhook', 'url']} style={{ flex: 1, minWidth: 300 }}>
              <Input placeholder={s?.webhook.has_url ? t('(stored; type to replace)') : 'https://chat.example.local/hooks/…'} autoComplete="off" />
            </Form.Item>
            <Form.Item>
              <Button icon={<SendOutlined />} loading={test.isPending && test.variables === 'webhook'} disabled={!s?.webhook.has_url} onClick={() => test.mutate('webhook')}>{t('Send a test')}</Button>
            </Form.Item>
          </Flex>
        </Card>
        <Card size="small" title={t('Email')} style={{ marginBottom: 16 }}>
          <Flex gap={16} wrap>
            <Form.Item label={t('On')} name={['email', 'enabled']} valuePropName="checked">
              <Switch />
            </Form.Item>
            <Form.Item label={t('SMTP server')} name={['email', 'host']} style={{ flex: 1, minWidth: 220 }}>
              <Input placeholder={t('smtp.example.local')} />
            </Form.Item>
            <Form.Item label={t('Port')} name={['email', 'port']}>
              <InputNumber min={1} max={65535} />
            </Form.Item>
            <Form.Item label={t('Encryption')} name={['email', 'security']} style={{ minWidth: 160 }}>
              <Select
                options={[
                  { value: 'starttls', label: t('STARTTLS') },
                  { value: 'tls', label: t('TLS (SMTPS)') },
                  { value: 'none', label: t('None') },
                ]}
              />
            </Form.Item>
          </Flex>
          <Flex gap={16} wrap>
            <Form.Item label={t('User (optional)')} name={['email', 'username']} style={{ minWidth: 200 }}>
              <Input autoComplete="off" />
            </Form.Item>
            <Form.Item label={t('Password')} name={['email', 'password']} style={{ minWidth: 200 }}>
              <Input.Password placeholder={s?.email.has_password ? t('(stored)') : ''} autoComplete="new-password" />
            </Form.Item>
            <Form.Item label={t('From')} name={['email', 'sender']} style={{ flex: 1, minWidth: 220 }}>
              <Input placeholder={t('es-manager@example.local')} />
            </Form.Item>
          </Flex>
          <Flex gap={16} align="end" wrap>
            <Form.Item label={t('To')} name={['email', 'recipients']} style={{ flex: 1, minWidth: 300 }}>
              <Select mode="tags" placeholder={t('dba-team@example.local')} tokenSeparators={[',', ' ']} />
            </Form.Item>
            <Form.Item>
              <Button icon={<SendOutlined />} loading={test.isPending && test.variables === 'email'} disabled={!s?.email.host} onClick={() => test.mutate('email')}>{t('Send a test')}</Button>
            </Form.Item>
          </Flex>
        </Card>
        {save.isError && <Alert type="error" showIcon title={save.error.message} style={{ marginBottom: 12 }} />}
        <Button type="primary" htmlType="submit" loading={save.isPending}>{t('Save')}</Button>
      </Form>
    </>
  )
}
