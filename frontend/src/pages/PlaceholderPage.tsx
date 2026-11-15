import { Result, Typography } from 'antd'

interface Props {
  title: string
  milestone: string
  description: string
}

/** A section that exists in the navigation but is delivered in a later milestone. */
export function PlaceholderPage({ title, milestone, description }: Props) {
  return (
    <>
      <Typography.Title level={2}>{title}</Typography.Title>
      <Result status="info" title={`Arrives in milestone ${milestone}`} subTitle={description} />
    </>
  )
}
