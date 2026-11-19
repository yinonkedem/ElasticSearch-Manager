import { Button, Result } from 'antd'
import { useNavigate } from 'react-router'
import { t } from '../i18n'

export function NotFoundPage() {
  const navigate = useNavigate()
  return (
    <Result
      status="404"
      title={t('Page not found')}
      extra={
        <Button type="primary" onClick={() => navigate('/')}>{t('Back to the fleet')}</Button>
      }
    />
  )
}

export function ForbiddenPage() {
  return <Result status="403" title={t('Not allowed')} subTitle={t('Your role does not give access to this page.')} />
}
