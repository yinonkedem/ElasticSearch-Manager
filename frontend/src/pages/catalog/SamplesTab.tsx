import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Card, Checkbox, Flex, Form, Input, Popconfirm, Radio, Select, Typography } from 'antd'
import { useState } from 'react'

import { api, type FamilyDetail, type SampleResult, unwrap } from '../../api/client'
import { bytes, dateTime } from '../../utils/format'

interface Values {
  index?: string
  size: number
  order: 'newest' | 'random'
  query?: string
  auth_type: 'basic' | 'api_key'
  username?: string
  password?: string
  api_key?: string
  remember: boolean
}

/** A few documents of one index, read live for an admin with an account that may read it; never stored. */
export function SamplesTab({ family }: { family: FamilyDetail }) {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [form] = Form.useForm<Values>()
  const saved = (family.samples as { saved_account?: string | null }).saved_account ?? null
  const [otherAccount, setOtherAccount] = useState(saved === null)
  const [result, setResult] = useState<{ data: SampleResult; at: string; order: Values['order'] } | null>(null)
  const authType = Form.useWatch('auth_type', form) ?? 'basic'
  const open = family.indices.filter((i) => i.status === 'open')
  const askAccount = otherAccount || saved === null

  const show = useMutation({
    mutationFn: async (values: Values) =>
      unwrap(
        await api.POST('/api/catalog/families/{family_id}/samples', {
          params: { path: { family_id: family.id } },
          body: {
            index: values.index,
            size: values.size,
            order: values.order,
            query: values.query?.trim() || undefined,
            account: askAccount
              ? {
                  auth_type: values.auth_type,
                  username: values.auth_type === 'basic' ? values.username : undefined,
                  password: values.auth_type === 'basic' ? values.password : undefined,
                  api_key: values.auth_type === 'api_key' ? values.api_key : undefined,
                }
              : undefined,
            remember: askAccount && values.remember,
          },
        }),
      ),
    onSuccess: (data, values) => {
      setResult({ data, at: new Date().toISOString(), order: values.order })
      form.setFieldsValue({ password: undefined, api_key: undefined }) // keep secrets no longer than needed
      if (data.saved_account !== saved) {
        setOtherAccount(false)
        void queryClient.invalidateQueries({ queryKey: ['family', family.id] })
      }
    },
    onError: (error) => void message.error(error.message),
  })
  const forget = useMutation({
    mutationFn: async () =>
      unwrap(
        await api.DELETE('/api/admin/clusters/{cluster_id}/sample-account', {
          params: { path: { cluster_id: family.cluster_id } },
        }),
      ),
    onSuccess: () => {
      setOtherAccount(true)
      void queryClient.invalidateQueries({ queryKey: ['family', family.id] })
    },
    onError: (error) => void message.error(error.message),
  })

  return (
    <Flex vertical gap={16}>
      <Typography.Text type="secondary">
        Reads a few documents live, with an Elasticsearch account that may read this index (not the monitoring
        account). Nothing is stored; each view is recorded in the portal audit log. Values of fields named like
        passwords, tokens or card numbers are hidden.
      </Typography.Text>
      <Form<Values>
        form={form}
        layout="vertical"
        initialValues={{ index: open[0]?.name, size: 5, order: 'newest', auth_type: 'basic', remember: false }}
        onFinish={(values) => show.mutate(values)}
        style={{ maxWidth: 720 }}
      >
        <Flex gap={12} wrap>
          <Form.Item label="Index" name="index" style={{ minWidth: 300, flex: 1 }}>
            <Select options={open.map((i) => ({ value: i.name, label: `${i.name} (${bytes(i.pri_store_bytes)})` }))} />
          </Form.Item>
          <Form.Item label="Documents" name="size">
            <Select style={{ width: 90 }} options={[5, 10, 20].map((n) => ({ value: n, label: n }))} />
          </Form.Item>
          <Form.Item label="Which" name="order">
            <Radio.Group optionType="button" options={[{ value: 'newest', label: 'Newest' }, { value: 'random', label: 'Random' }]} />
          </Form.Item>
        </Flex>
        <Form.Item label="Filter (optional)" name="query" extra="Lucene query syntax, e.g. status:FAILED AND host.name:legacy-1">
          <Input allowClear placeholder="status:FAILED" />
        </Form.Item>
        {saved && !otherAccount ? (
          <Flex gap={8} align="center" wrap style={{ marginBottom: 16 }}>
            <Typography.Text>
              Reading as the account saved for {family.cluster}: <Typography.Text strong>{saved}</Typography.Text>
            </Typography.Text>
            <Button size="small" onClick={() => setOtherAccount(true)}>
              Use another account
            </Button>
            <Popconfirm title={`Delete the saved account for ${family.cluster}?`} onConfirm={() => forget.mutate()}>
              <Button size="small" danger loading={forget.isPending}>
                Delete saved account
              </Button>
            </Popconfirm>
          </Flex>
        ) : (
          <Card size="small" title="Account that may read this index" style={{ marginBottom: 16 }}>
            <Form.Item name="auth_type">
              <Radio.Group options={[{ value: 'basic', label: 'User and password' }, { value: 'api_key', label: 'API key' }]} />
            </Form.Item>
            {authType === 'basic' ? (
              <Flex gap={12}>
                <Form.Item label="User" name="username" style={{ flex: 1 }} rules={[{ required: true, message: 'Enter the user' }]}>
                  <Input autoComplete="off" placeholder="your own user, or esm-sample" />
                </Form.Item>
                <Form.Item label="Password" name="password" style={{ flex: 1 }} rules={[{ required: true, message: 'Enter the password' }]}>
                  <Input.Password autoComplete="new-password" />
                </Form.Item>
              </Flex>
            ) : (
              <Form.Item label="API key (encoded value)" name="api_key" rules={[{ required: true, message: 'Paste the API key' }]}>
                <Input.Password autoComplete="new-password" />
              </Form.Item>
            )}
            <Form.Item name="remember" valuePropName="checked" style={{ marginBottom: 0 }}
              extra="Otherwise it is used for this request only and forgotten.">
              <Checkbox>Save this account for {family.cluster} (encrypted)</Checkbox>
            </Form.Item>
          </Card>
        )}
        <Button type="primary" htmlType="submit" loading={show.isPending} disabled={open.length === 0}>
          Show documents
        </Button>
      </Form>

      {result && (
        <Flex vertical gap={8}>
          <Typography.Text type="secondary">
            {result.data.documents.length} document(s) of {result.data.index}
            {result.order === 'random'
              ? ', picked at random'
              : result.data.sorted_by
                ? `, newest by ${result.data.sorted_by}`
                : ' in stored order (the index has no time field to sort by)'}
            , read as {result.data.account} at {dateTime(result.at)}.
            {result.data.hidden_values > 0 && ` ${result.data.hidden_values} sensitive-looking value(s) hidden.`}
          </Typography.Text>
          {result.data.documents.length === 0 && <Alert type="info" showIcon title="No documents match." />}
          {result.data.documents.map((doc) => (
            <Card key={`${doc.index}/${doc.id}`} size="small" title={<Typography.Text code>{doc.id}</Typography.Text>}
              extra={<Typography.Text type="secondary">{doc.index}</Typography.Text>}>
              <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap', wordBreak: 'break-word', maxHeight: 360, overflow: 'auto' }}>
                {doc.source ? JSON.stringify(doc.source, null, 2) : '(no _source: this index does not keep the original documents)'}
              </pre>
            </Card>
          ))}
        </Flex>
      )}
    </Flex>
  )
}
