import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Card, Flex, Form, Input, InputNumber, Skeleton, Typography } from 'antd'

import { api, unwrap } from '../../api/client'
import { ago } from '../../utils/format'
import { type ConnectionValues, ConnectionFields, connectionPayload } from './ConnectionForm'

interface TelemetryValues extends ConnectionValues {
  prefix: string
  replicas: number
  retention_days: number
  downsample_after_days: number
}

interface TelemetryState {
  configured: boolean
  config?: Partial<TelemetryValues> & { has_ca?: boolean; username?: string | null; enabled?: boolean }
  status?: { ok: boolean; error: string | null; at: string } | null
}

export function TelemetryPage() {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [form] = Form.useForm<TelemetryValues>()
  const state = useQuery({
    queryKey: ['telemetry-admin'],
    queryFn: async () => unwrap(await api.GET('/api/admin/telemetry')) as unknown as TelemetryState,
    refetchInterval: 30_000,
  })
  const save = useMutation({
    mutationFn: async (values: TelemetryValues) =>
      unwrap(
        await api.PUT('/api/admin/telemetry', {
          body: {
            ...connectionPayload(values),
            prefix: values.prefix,
            replicas: values.replicas,
            retention_days: values.retention_days,
            downsample_after_days: values.downsample_after_days,
          },
        }),
      ),
    onSuccess: async () => {
      message.success('Telemetry store ready: lifecycle policy and data streams templates created')
      await queryClient.invalidateQueries({ queryKey: ['telemetry-admin'] })
    },
  })

  if (state.isPending) return <Skeleton active />
  const current = state.data
  const status = current?.status

  return (
    <>
      <Typography.Title level={2}>Telemetry store</Typography.Title>
      <Typography.Paragraph type="secondary" style={{ maxWidth: 820 }}>
        An Elasticsearch cluster (8.7 or newer) that keeps the history behind the charts in its own data streams
        (<Typography.Text code>esm-*</Typography.Text>). Use a dedicated account with the{' '}
        <Typography.Text code>esm_telemetry_writer</Typography.Text> role: it can only touch those data streams.
        Samples are kept at full detail first, then downsampled to hourly points, then deleted.
      </Typography.Paragraph>
      {status && (
        <Alert
          style={{ marginBottom: 16, maxWidth: 820 }}
          type={status.ok ? 'success' : 'error'}
          showIcon
          title={status.ok ? `Receiving history (last write ${ago(status.at)})` : `Writing failed ${ago(status.at)}`}
          description={status.error ?? undefined}
        />
      )}
      <Card style={{ maxWidth: 820 }}>
        <Form<TelemetryValues>
          form={form}
          layout="vertical"
          requiredMark="optional"
          initialValues={{
            auth_type: 'basic',
            tls_mode: 'strict',
            prefix: 'esm',
            replicas: 1,
            retention_days: 400,
            downsample_after_days: 30,
            username: 'esm-telemetry',
            hosts: [],
            ...(current?.config ?? {}),
            ...(current?.config?.username ? { username: current.config.username } : {}),
          }}
          onFinish={(values) => save.mutate(values)}
        >
          <ConnectionFields storedSecret={Boolean(current?.configured)} storedCa={Boolean(current?.config?.has_ca)} />
          <Flex gap={12} wrap>
            <Form.Item label="Name prefix" name="prefix" rules={[{ required: true, pattern: /^[a-z][a-z0-9_-]{0,30}$/ }]}>
              <Input style={{ width: 120 }} />
            </Form.Item>
            <Form.Item label="Replicas" name="replicas">
              <InputNumber min={0} max={5} />
            </Form.Item>
            <Form.Item label="Full detail for (days)" name="downsample_after_days">
              <InputNumber min={1} max={365} />
            </Form.Item>
            <Form.Item label="Keep history for (days)" name="retention_days">
              <InputNumber min={7} max={3650} />
            </Form.Item>
          </Flex>
          {save.isError && <Alert type="error" showIcon title={save.error.message} style={{ marginBottom: 12 }} />}
          <Button type="primary" htmlType="submit" loading={save.isPending}>
            Test, prepare and save
          </Button>
        </Form>
      </Card>
    </>
  )
}
