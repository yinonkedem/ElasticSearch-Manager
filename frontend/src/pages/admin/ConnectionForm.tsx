import { CheckCircleFilled, CloseCircleFilled, MinusCircleOutlined, UploadOutlined } from '@ant-design/icons'
import { Alert, Button, Descriptions, Flex, Form, Input, Radio, Select, Tag, Typography, Upload } from 'antd'

import type { ConnectionCheck } from '../../api/client'
import { INK, STATUS } from '../../theme/viz'

export interface ConnectionValues {
  hosts: string[]
  auth_type: 'basic' | 'api_key' | 'none'
  username?: string
  password?: string
  api_key?: string
  ca_pem?: string
  tls_mode: 'strict' | 'relaxed' | 'insecure'
}

/** The connection part of a form: nodes, credentials, CA and TLS mode. Used for clusters and the telemetry store. */
export function ConnectionFields({ storedSecret, storedCa }: { storedSecret: boolean; storedCa: boolean }) {
  const form = Form.useFormInstance()
  const authType = Form.useWatch('auth_type', form) as ConnectionValues['auth_type'] | undefined
  const keep = storedSecret ? 'Leave empty to keep the stored one' : undefined
  return (
    <>
      <Form.Item
        label="Node URLs"
        name="hosts"
        rules={[{ required: true, message: 'Add at least one node URL' }]}
        extra="List two or more nodes of the cluster: if one is down, ES Manager uses the next. Press Enter after each."
      >
        <Select mode="tags" open={false} tokenSeparators={[',', ' ']} placeholder="https://es-node-01.example.local:9200" />
      </Form.Item>
      <Form.Item label="Authentication" name="auth_type">
        <Radio.Group
          options={[
            { value: 'basic', label: 'User and password' },
            { value: 'api_key', label: 'API key' },
            { value: 'none', label: 'None (security disabled)' },
          ]}
        />
      </Form.Item>
      {authType === 'basic' && (
        <Flex gap={12}>
          <Form.Item label="User" name="username" style={{ flex: 1 }} rules={[{ required: true, message: 'Enter the user' }]}>
            <Input autoComplete="off" placeholder="esm-monitor" />
          </Form.Item>
          <Form.Item label="Password" name="password" style={{ flex: 1 }} rules={[{ required: !storedSecret, message: 'Enter the password' }]}>
            <Input.Password autoComplete="new-password" placeholder={keep} />
          </Form.Item>
        </Flex>
      )}
      {authType === 'api_key' && (
        <Form.Item label="API key (encoded value)" name="api_key" rules={[{ required: !storedSecret, message: 'Paste the encoded API key' }]}>
          <Input.Password autoComplete="new-password" placeholder={keep ?? 'The "encoded" value returned by Elasticsearch'} />
        </Form.Item>
      )}
      <Form.Item
        label="CA certificate (PEM)"
        extra={storedCa ? 'A CA certificate is stored. Paste or upload a new one to replace it.' : 'The certificate of the CA that signed the cluster\'s HTTPS certificates.'}
      >
        <Flex vertical gap={6}>
          <Form.Item name="ca_pem" noStyle>
            <Input.TextArea rows={3} placeholder="-----BEGIN CERTIFICATE-----" style={{ fontFamily: 'monospace', fontSize: 12 }} />
          </Form.Item>
          <Upload
            accept=".pem,.crt,.cer"
            showUploadList={false}
            beforeUpload={(file) => {
              void file.text().then((text) => form.setFieldValue('ca_pem', text))
              return false
            }}
          >
            <Button size="small" icon={<UploadOutlined />}>
              Load from file
            </Button>
          </Upload>
        </Flex>
      </Form.Item>
      <Form.Item label="Certificate checking" name="tls_mode">
        <Radio.Group>
          <Flex vertical gap={4}>
            <Radio value="strict">Strict (recommended)</Radio>
            <Radio value="relaxed">Relaxed: for older internal CAs (the chain and host name are still checked)</Radio>
            <Radio value="insecure">
              <Typography.Text type="danger">Off: no checking at all (testing only)</Typography.Text>
            </Radio>
          </Flex>
        </Radio.Group>
      </Form.Item>
    </>
  )
}

export function TestResult({ result }: { result: ConnectionCheck | null }) {
  if (!result) return null
  if (!result.ok) {
    return <Alert type="error" showIcon title="Connection failed" description={result.error} />
  }
  const caps = Object.entries(result.capabilities ?? {})
  return (
    <Flex vertical gap={10}>
      <Alert
        type="success"
        showIcon
        title={`Connected to "${result.cluster?.name}" (Elasticsearch ${result.cluster?.version})`}
        description={`Answered by ${result.host}`}
      />
      {result.warnings.map((w) => (
        <Alert key={w} type="warning" showIcon title={w} />
      ))}
      <Descriptions
        size="small"
        column={1}
        bordered
        items={[
          {
            key: 'user',
            label: 'Account',
            children: result.user ? (
              <span>
                {result.user.username} <Typography.Text type="secondary">roles: {result.user.roles?.join(', ')}</Typography.Text>
              </span>
            ) : (
              'unknown'
            ),
          },
          { key: 'license', label: 'License', children: result.license?.type ?? 'unknown' },
          {
            key: 'features',
            label: 'Features this account allows',
            children: (
              <Flex vertical gap={2}>
                {caps.map(([key, cap]) => (
                  <span key={key}>
                    {cap.ok ? (
                      <CheckCircleFilled style={{ color: STATUS.good, marginRight: 6 }} aria-label="allowed" />
                    ) : cap.optional ? (
                      <MinusCircleOutlined style={{ color: INK.muted, marginRight: 6 }} aria-label="optional, not granted" />
                    ) : (
                      <CloseCircleFilled style={{ color: STATUS.critical, marginRight: 6 }} aria-label="not allowed" />
                    )}
                    {cap.label}
                    {!cap.ok && (
                      <Tag style={{ marginLeft: 6 }}>
                        {cap.optional ? 'optional: ' : ''}needs {cap.needs}
                      </Tag>
                    )}
                  </span>
                ))}
              </Flex>
            ),
          },
        ]}
      />
    </Flex>
  )
}

/** Values to send: empty secret/CA fields mean "keep the stored one". */
export function connectionPayload(values: ConnectionValues) {
  return {
    hosts: values.hosts,
    auth_type: values.auth_type,
    username: values.auth_type === 'basic' ? values.username : undefined,
    password: values.password || undefined,
    api_key: values.api_key || undefined,
    ca_pem: values.ca_pem?.trim() ? values.ca_pem : undefined,
    tls_mode: values.tls_mode,
  }
}
