import { LockOutlined, UserOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Form, Input, Typography } from 'antd'
import { useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router'

import { ApiError } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { bannerBorder, EnvironmentTag, usePortal } from '../portal'
import { t } from '../i18n'
import { SignInSwitches } from '../i18n/Switches'

interface Credentials {
  username: string
  password: string
}

export function LoginPage() {
  const { user, login } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const portal = usePortal().data
  const from = (location.state as { from?: string } | null)?.from ?? '/'

  if (user) {
    return <Navigate to={from} replace />
  }

  async function onFinish({ username, password }: Credentials) {
    setSubmitting(true)
    setError(null)
    try {
      await login(username, password)
      navigate(from, { replace: true })
    } catch (err) {
      setError(err instanceof ApiError ? err.message : t('The server could not be reached.'))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center', padding: 16, borderTop: bannerBorder(portal) }}>
      <Card style={{ width: 380 }}>
        <div style={{ textAlign: 'center', marginBottom: 24 }}>
          <img src="/favicon.svg" alt="" width={48} height={48} />
          <Typography.Title level={3} style={{ margin: '12px 0 4px' }}>
            ES Manager
          </Typography.Title>
          <Typography.Text type="secondary">{t('Elasticsearch fleet portal')}</Typography.Text>
          {portal?.name && (
            <div style={{ marginTop: 14 }}>
              <EnvironmentTag portal={portal} size="large" />
            </div>
          )}
        </div>
        {error && <Alert type="error" title={error} showIcon style={{ marginBottom: 16 }} />}
        <Form<Credentials> layout="vertical" onFinish={onFinish} requiredMark={false}>
          <Form.Item label={t('Username')} name="username" rules={[{ required: true, message: t('Enter your username') }]}>
            <Input prefix={<UserOutlined />} autoComplete="username" autoFocus />
          </Form.Item>
          <Form.Item label={t('Password')} name="password" rules={[{ required: true, message: t('Enter your password') }]}>
            <Input.Password prefix={<LockOutlined />} autoComplete="current-password" />
          </Form.Item>
          <Button type="primary" htmlType="submit" block loading={submitting}>{t('Sign in')}</Button>
          {portal?.directory_sign_in && (
            <Typography.Paragraph type="secondary" style={{ margin: '12px 0 0', textAlign: 'center' }}>{t('Use your organization (AD) account.')}</Typography.Paragraph>
          )}
        </Form>
        <SignInSwitches />
      </Card>
    </div>
  )
}
