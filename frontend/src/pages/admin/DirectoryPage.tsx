import { CheckCircleFilled, CloseCircleFilled, MinusCircleOutlined, PlusOutlined, UploadOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  App,
  Button,
  Card,
  Collapse,
  Flex,
  Form,
  Input,
  InputNumber,
  Radio,
  Select,
  Skeleton,
  Space,
  Switch,
  Tag,
  Typography,
  Upload,
} from 'antd'
import { useState } from 'react'

import { api, unwrap } from '../../api/client'
import { STATUS } from '../../theme/viz'
import { t } from '../../i18n'
import { roleLabel } from '../../i18n/Switches'

type Settings = Awaited<ReturnType<typeof load>>
type TestResult = Awaited<ReturnType<typeof runTest>>

async function load() {
  return unwrap(await api.GET('/api/admin/directory'))
}

async function runTest(body: { settings: Settings & { bind_password?: string }; username?: string; password?: string }) {
  return unwrap(await api.POST('/api/admin/directory/test', { body }))
}

/** A group picker: search the directory as you type, or paste a group name or DN. */
export function GroupSelect({ value, onChange, mode, placeholder }: {
  value?: string | string[]
  onChange?: (value: string | string[]) => void
  mode?: 'tags'
  placeholder?: string
}) {
  const [text, setText] = useState('')
  const groups = useQuery({
    queryKey: ['directory-groups', text],
    enabled: text.length >= 2,
    retry: false,
    queryFn: async () => unwrap(await api.GET('/api/directory/groups', { params: { query: { q: text } } })),
  })
  const options = (groups.data ?? []).map((g) => ({ value: g.name, label: <span>{g.name} <Typography.Text type="secondary" style={{ fontSize: 12 }}>{g.dn}</Typography.Text></span> }))
  if (!mode && text && !options.some((o) => o.value === text)) options.unshift({ value: text, label: <span>{text}</span> })
  return (
    <Select
      mode={mode}
      showSearch
      value={value}
      onChange={onChange}
      onSearch={setText}
      filterOption={false}
      placeholder={placeholder ?? t('Group name, e.g. ES-DBA')}
      notFoundContent={groups.isFetching ? t('Searching…') : text.length >= 2 ? t('No group found: you can still type its name or DN') : t('Type to search the directory')}
      options={options}
      style={{ minWidth: 280 }}
    />
  )
}

function Steps({ result }: { result: TestResult }) {
  return (
    <Flex vertical gap={6}>
      {result.steps.map((step, i) => (
        <span key={i}>
          {step.ok ? (
            <CheckCircleFilled style={{ color: STATUS.good, marginInlineEnd: 6 }} aria-label={t('passed')} />
          ) : (
            <CloseCircleFilled style={{ color: STATUS.critical, marginInlineEnd: 6 }} aria-label={t('failed')} />
          )}
          {step.name}
          {step.detail && <Typography.Text type="secondary"> · {step.detail}</Typography.Text>}
        </span>
      ))}
      {(result.groups ?? []).length > 0 && (
        <div>
          <Typography.Text type="secondary">{t('Groups:')}{' '}</Typography.Text>
          <Flex gap={4} wrap style={{ display: 'inline-flex' }}>
            {(result.groups ?? []).map((g) => <Tag key={g.dn} title={g.dn}>{g.name}</Tag>)}
          </Flex>
        </div>
      )}
    </Flex>
  )
}

export function DirectoryPage() {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [form] = Form.useForm<Settings & { bind_password?: string }>()
  const [tester, setTester] = useState<{ username?: string; password?: string }>({})
  const settings = useQuery({ queryKey: ['directory'], queryFn: load })
  const groupMode = Form.useWatch('group_mode', form)
  const save = useMutation({
    mutationFn: async (values: Settings & { bind_password?: string }) =>
      unwrap(await api.PUT('/api/admin/directory', { body: { ...values, bind_password: values.bind_password || null } })),
    onSuccess: (saved) => {
      void message.success(saved.enabled ? t('Saved: AD accounts can sign in') : t('Saved (AD sign-in is off)'))
      form.setFieldValue('bind_password', undefined)
      void queryClient.invalidateQueries({ queryKey: ['directory'] })
      void queryClient.invalidateQueries({ queryKey: ['portal'] })
    },
    onError: (error) => void message.error(error.message),
  })
  const test = useMutation({
    mutationFn: async () => runTest({ settings: form.getFieldsValue(true), username: tester.username || undefined, password: tester.password || undefined }),
    onError: (error) => void message.error(error.message),
  })

  if (settings.isError) return <Alert type="error" showIcon title={settings.error.message} />
  if (!settings.data) return <Skeleton active />

  return (
    <Flex vertical gap={16} style={{ maxWidth: 980 }}>
      <div>
        <Typography.Title level={2}>{t('Directory (AD)')}</Typography.Title>
        <Typography.Paragraph type="secondary">{t('Let people sign in with their Active Directory account, over LDAPS. Their AD groups decide their portal role, and the projects they belong to (each project lists its groups). Local accounts keep working, so the local admin stays your way in if AD is unreachable.')}</Typography.Paragraph>
      </div>
      <Form form={form} layout="vertical" initialValues={settings.data} onFinish={(values) => save.mutate(values)}>
        <Card size="small" title={t('Connection')}>
          <Form.Item name="enabled" valuePropName="checked" label={t('Sign-in with AD')}>
            <Switch />
          </Form.Item>
          <Form.Item label={t('LDAPS addresses')} name="urls" rules={[{ required: true, message: t('Add at least one ldaps:// address') }]}
            extra={t('Two or more domain controllers, tried in order. Press Enter after each.')}>
            <Select mode="tags" open={false} tokenSeparators={[',', ' ']} placeholder={t('ldaps://dc01.example.local:636')} />
          </Form.Item>
          <Flex gap={12} wrap>
            <Form.Item label={t('Service account')} name="bind_dn" style={{ flex: 2, minWidth: 320 }}
              extra={t('A read-only account that may search users and groups: its DN, or user@domain.')}>
              <Input placeholder={t('CN=svc-esm,OU=Service Accounts,DC=example,DC=local')} />
            </Form.Item>
            <Form.Item label={t('Password')} name="bind_password" style={{ flex: 1, minWidth: 220 }}
              extra={settings.data.has_password ? t('A password is stored. Leave empty to keep it.') : undefined}>
              <Input.Password autoComplete="new-password" />
            </Form.Item>
          </Flex>
          <Form.Item label={t('Search users under')} name="user_base" rules={[{ required: true, message: t('Enter the base DN') }]}>
            <Input placeholder={t('DC=example,DC=local')} />
          </Form.Item>
          <Form.Item label={t('CA certificate (PEM)')} extra={t("The CA that signed the domain controllers' certificates. Empty: the organization CA bundle (Helm caBundle).")}>
            <Flex vertical gap={6}>
              <Form.Item name="ca_pem" noStyle>
                <Input.TextArea rows={3} placeholder={t('-----BEGIN CERTIFICATE-----')} style={{ fontFamily: 'monospace', fontSize: 12 }} />
              </Form.Item>
              <Upload accept=".pem,.crt,.cer" showUploadList={false}
                beforeUpload={(file) => { void file.text().then((text) => form.setFieldValue('ca_pem', text)); return false }}>
                <Button size="small" icon={<UploadOutlined />}>{t('Load from file')}</Button>
              </Upload>
            </Flex>
          </Form.Item>
          <Form.Item label={t('Certificate checking')} name="tls_mode">
            <Radio.Group options={[
              { value: 'strict', label: t('Strict (recommended)') },
              { value: 'relaxed', label: t('Relaxed: for older internal CAs (chain and host name still checked)') },
            ]} />
          </Form.Item>
          <Collapse ghost items={[{
            key: 'advanced',
            label: t('Users and groups (AD defaults)'),
            children: (
              <>
                <Form.Item label={t('User filter')} name="user_filter" extra={t('{username} is what the person types.')}>
                  <Input />
                </Form.Item>
                <Flex gap={12} wrap>
                  <Form.Item label={t('User name attribute')} name="username_attribute"><Input /></Form.Item>
                  <Form.Item label={t('Display name attribute')} name="display_name_attribute"><Input /></Form.Item>
                  <Form.Item label={t('Email attribute')} name="email_attribute"><Input /></Form.Item>
                  <Form.Item label={t('Timeout (s)')} name="timeout"><InputNumber min={2} max={60} /></Form.Item>
                </Flex>
                <Form.Item label={t('Groups')} name="group_mode">
                  <Radio.Group>
                    <Flex vertical gap={4}>
                      <Radio value="nested">{t("All the user's groups, including groups inside groups (AD, recommended)")}</Radio>
                      <Radio value="member_of">{t("Direct groups only (the user's memberOf)")}</Radio>
                      <Radio value="filter">{t('A search of your own')}</Radio>
                    </Flex>
                  </Radio.Group>
                </Form.Item>
                {groupMode === 'filter' && (
                  <Form.Item label={t('Group filter')} name="group_filter" extra={t('{user_dn} and {username} are filled in.')}>
                    <Input />
                  </Form.Item>
                )}
                <Form.Item label={t('Search groups under')} name="group_base" extra={t('Empty: the same base as users.')}>
                  <Input placeholder={t('OU=Groups,DC=example,DC=local')} />
                </Form.Item>
              </>
            ),
          }]} />
        </Card>

        <Card size="small" title={t('Portal roles from AD groups')} style={{ marginTop: 16 }}>
          <Typography.Paragraph type="secondary">{t('Members of these groups get the role. Project groups are set on each project (Projects → a project → Edit); their members become developers of that project. Anyone in none of these groups cannot sign in.')}</Typography.Paragraph>
          <Form.List name="role_mappings">
            {(fields, { add, remove }) => (
              <Flex vertical gap={8}>
                {fields.map((field) => (
                  <Space key={field.key} align="baseline" wrap>
                    <Form.Item name={[field.name, 'group']} noStyle rules={[{ required: true, message: t('Group') }]}>
                      <GroupSelect />
                    </Form.Item>
                    <Form.Item name={[field.name, 'role']} noStyle initialValue="viewer">
                      <Select style={{ width: 140 }} options={[
                        { value: 'admin', label: roleLabel('admin') },
                        { value: 'viewer', label: roleLabel('viewer') },
                        { value: 'developer', label: roleLabel('developer') },
                      ]} />
                    </Form.Item>
                    <MinusCircleOutlined onClick={() => remove(field.name)} aria-label={t('Remove mapping')} />
                  </Space>
                ))}
                <Button icon={<PlusOutlined />} onClick={() => add({ role: 'admin' })} style={{ alignSelf: 'flex-start' }}>{t('Add group')}</Button>
              </Flex>
            )}
          </Form.List>
        </Card>

        <Card size="small" title={t('Test')} style={{ marginTop: 16 }}>
          <Typography.Paragraph type="secondary">{t('Tries the settings above (saved or not). With a user, shows their groups and what they would get; with their password too, checks it. Nothing is stored.')}</Typography.Paragraph>
          <Flex gap={8} wrap align="center">
            <Input placeholder={t('User name (optional)')} style={{ width: 200 }} value={tester.username}
              onChange={(e) => setTester((prev) => ({ ...prev, username: e.target.value }))} />
            <Input.Password placeholder={t('Their password (optional)')} style={{ width: 220 }} autoComplete="new-password"
              value={tester.password} onChange={(e) => setTester((prev) => ({ ...prev, password: e.target.value }))} />
            <Button onClick={() => test.mutate()} loading={test.isPending}>{t('Test')}</Button>
          </Flex>
          {test.data && (
            <div style={{ marginTop: 12 }}>
              <Steps result={test.data} />
            </div>
          )}
        </Card>

        <Button type="primary" htmlType="submit" loading={save.isPending} style={{ marginTop: 16 }}>{t('Save')}</Button>
      </Form>
    </Flex>
  )
}
