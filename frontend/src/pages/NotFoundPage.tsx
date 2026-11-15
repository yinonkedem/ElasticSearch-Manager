import { Button, Result } from 'antd'
import { useNavigate } from 'react-router'

export function NotFoundPage() {
  const navigate = useNavigate()
  return (
    <Result
      status="404"
      title="Page not found"
      extra={
        <Button type="primary" onClick={() => navigate('/')}>
          Back to the fleet
        </Button>
      }
    />
  )
}

export function ForbiddenPage() {
  return <Result status="403" title="Not allowed" subTitle="Your role does not give access to this page." />
}
