import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Card, Checkbox, Flex, Form, Input, Radio, Select, Skeleton, Typography } from 'antd'
import { useEffect } from 'react'
import { useNavigate, useParams } from 'react-router'

import { api, type Automation, type AutomationField, type AutomationSpec, unwrap } from '../../api/client'
import { msg, t, tOptions } from '../../i18n'

const KINDS = [
  { value: 'text', label: msg('Text') },
  { value: 'name', label: msg('Name (letters, digits, . _ - @)') },
  { value: 'patterns', label: msg('Index patterns (a list)') },
  { value: 'group', label: msg('AD group (DN)') },
  { value: 'role', label: msg('A role on the cluster') },
  { value: 'number', label: msg('Whole number') },
  { value: 'choice', label: msg('A choice from a list') },
  { value: 'secret', label: msg('Secret (a password: used for the run, never kept or shown)') },
]

interface StepValues {
  title: string
  kind: 'request' | 'copy_role'
  method: 'GET' | 'PUT' | 'POST'
  path: string
  body: string // JSON text while editing
  source?: string
  name?: string
  patterns?: string
}

interface Values {
  name: string
  description?: string
  fields: { key: string; label: string; kind: string; required: boolean; default?: string; help?: string; options?: string[] }[]
  steps: StepValues[]
}

/** A new automation starts as an example to change: a read role for some index patterns. */
const example = (): Values => ({
  name: '',
  fields: [
    { key: 'role', label: t('Role name'), kind: 'name', required: true },
    { key: 'patterns', label: t('Index patterns'), kind: 'patterns', required: true },
  ],
  steps: [
    {
      title: 'Role {{role}}',
      kind: 'request',
      method: 'PUT',
      path: '_security/role/{{role}}',
      body: JSON.stringify({ indices: [{ names: ['{{patterns}}'], privileges: ['read', 'view_index_metadata'] }] }, null, 2),
    },
  ],
})

function toValues(a: Automation): Values {
  return {
    name: a.name,
    description: a.description ?? undefined,
    fields: (a.fields ?? []).map((f) => ({ key: f.key, label: f.label, kind: f.kind, required: f.required, default: f.default ?? undefined, help: f.help ?? undefined, options: f.options })),
    steps: a.steps.map((s) => ({
      title: s.title,
      kind: s.kind,
      method: s.method,
      path: s.path,
      body: s.body === null || s.body === undefined ? '' : JSON.stringify(s.body, null, 2),
      source: s.source ?? undefined,
      name: s.name ?? undefined,
      patterns: s.patterns ?? undefined,
    })),
  }
}

function toSpec(values: Values): AutomationSpec {
  return {
    name: values.name.trim(),
    description: values.description?.trim() || null,
    fields: (values.fields ?? []).map((f) => ({
      key: f.key.trim(),
      label: f.label.trim(),
      kind: f.kind as AutomationField['kind'],
      required: f.required,
      default: f.default?.trim() || null,
      help: f.help?.trim() || null,
      options: f.kind === 'choice' ? (f.options ?? []) : [],
    })),
    steps: values.steps.map((s) =>
      s.kind === 'copy_role'
        ? { title: s.title, kind: 'copy_role', method: 'PUT', path: '', body: null, source: s.source ?? null, name: s.name ?? null, patterns: s.patterns ?? null }
        : { title: s.title, kind: 'request', method: s.method, path: s.path.trim(), body: s.body.trim() ? (JSON.parse(s.body) as unknown) : null },
    ),
  }
}

/** Makes or changes an automation of this portal: its fields and the Elasticsearch requests they go into. */
export function AutomationEditor() {
  const { slug } = useParams()
  const navigate = useNavigate()
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [form] = Form.useForm<Values>()
  const existing = useQuery({
    queryKey: ['automation', slug],
    enabled: !!slug,
    queryFn: async (): Promise<Automation> => unwrap(await api.GET('/api/automations/{slug}', { params: { path: { slug: slug ?? '' } } })),
  })
  useEffect(() => {
    if (existing.data) form.setFieldsValue(toValues(existing.data))
  }, [existing.data, form])

  const save = useMutation({
    mutationFn: async (values: Values) => {
      const body = toSpec(values)
      return slug
        ? unwrap(await api.PUT('/api/automations/{slug}', { params: { path: { slug } }, body }))
        : unwrap(await api.POST('/api/automations', { body }))
    },
    onSuccess: (saved) => {
      void message.success(t('Saved'))
      void queryClient.invalidateQueries({ queryKey: ['automations'] })
      queryClient.setQueryData(['automation', saved.slug], saved)
      navigate(`/admin/automations/${saved.slug}`)
    },
  })

  if (slug && existing.isPending) return <Skeleton active />
  if (existing.isError) return <Alert type="error" showIcon title={existing.error.message} />
  if (existing.data?.builtin) return <Alert type="info" showIcon title={t('A built-in automation cannot be changed: copy it first')} />

  return (
    <Flex vertical gap={12} style={{ maxWidth: 1100 }}>
      <Typography.Title level={3} style={{ margin: 0 }}>
        {slug ? t('Edit the automation') : t('New automation')}
      </Typography.Title>
      <Typography.Text type="secondary">
        {t('Fields are what the person running it fills in. Steps are Elasticsearch requests; write {{key}} where a field goes, in the path or anywhere in the body. A list field written alone ("{{patterns}}") becomes the list.')}
      </Typography.Text>
      <Form form={form} layout="vertical" initialValues={slug ? undefined : example()} onFinish={(values) => save.mutate(values)}>
        <Card size="small">
          <Form.Item label={t('Name')} name="name" rules={[{ required: true, whitespace: true, message: t('Give it a name') }]}>
            <Input maxLength={200} placeholder={t('For example: Writer role for a team')} />
          </Form.Item>
          <Form.Item label={t('Description')} name="description">
            <Input.TextArea autoSize={{ minRows: 2, maxRows: 6 }} maxLength={4000} />
          </Form.Item>
        </Card>

        <Typography.Title level={5}>{t('Fields')}</Typography.Title>
        <Form.List name="fields">
          {(items, { add, remove }) => (
            <Flex vertical gap={8}>
              {items.map((item) => (
                <Card key={item.key} size="small">
                  <Flex gap={12} wrap align="start">
                    <Form.Item label={t('Key')} name={[item.name, 'key']} rules={[{ required: true, pattern: /^[a-z][a-z0-9_]{0,39}$/, message: t('Lowercase letters, digits and _') }]}>
                      <Input style={{ width: 140 }} dir="ltr" />
                    </Form.Item>
                    <Form.Item label={t('Label')} name={[item.name, 'label']} rules={[{ required: true, whitespace: true, message: t('Required') }]}>
                      <Input style={{ width: 220 }} />
                    </Form.Item>
                    <Form.Item label={t('Kind')} name={[item.name, 'kind']} initialValue="text">
                      <Select options={tOptions(KINDS)} style={{ width: 240 }} />
                    </Form.Item>
                    <Form.Item label={t('Default')} name={[item.name, 'default']}>
                      <Input style={{ width: 160 }} />
                    </Form.Item>
                    <Form.Item label=" " name={[item.name, 'required']} valuePropName="checked" initialValue>
                      <Checkbox>{t('Required')}</Checkbox>
                    </Form.Item>
                    <Button type="text" danger icon={<DeleteOutlined />} aria-label={t('Remove the field')} onClick={() => remove(item.name)} style={{ marginTop: 30 }} />
                  </Flex>
                  <Form.Item label={t('Help text')} name={[item.name, 'help']} style={{ marginBottom: 0 }}>
                    <Input maxLength={500} />
                  </Form.Item>
                  <Form.Item noStyle shouldUpdate>
                    {() =>
                      form.getFieldValue(['fields', item.name, 'kind']) === 'choice' ? (
                        <Form.Item label={t('Options')} name={[item.name, 'options']} style={{ marginTop: 12, marginBottom: 0 }}>
                          <Select mode="tags" tokenSeparators={[',']} open={false} suffixIcon={null} />
                        </Form.Item>
                      ) : null
                    }
                  </Form.Item>
                </Card>
              ))}
              <Button icon={<PlusOutlined />} onClick={() => add({ kind: 'text', required: true })} style={{ alignSelf: 'start' }}>
                {t('Add a field')}
              </Button>
            </Flex>
          )}
        </Form.List>

        <Typography.Title level={5}>{t('Steps')}</Typography.Title>
        <Form.List name="steps">
          {(items, { add, remove }) => (
            <Flex vertical gap={8}>
              {items.map((item, n) => (
                <Card
                  key={item.key}
                  size="small"
                  title={t('Step {number}', { number: n + 1 })}
                  extra={items.length > 1 && <Button type="text" danger icon={<DeleteOutlined />} aria-label={t('Remove the step')} onClick={() => remove(item.name)} />}
                >
                  <Form.Item label={t('Title')} name={[item.name, 'title']} rules={[{ required: true, whitespace: true, message: t('Required') }]}>
                    <Input placeholder={t('Role {{role}}')} />
                  </Form.Item>
                  <Form.Item label={t('Kind')} name={[item.name, 'kind']} initialValue="request">
                    <Radio.Group
                      options={[
                        { value: 'request', label: t('An Elasticsearch request') },
                        { value: 'copy_role', label: t('Copy a role for other index patterns') },
                      ]}
                    />
                  </Form.Item>
                  <Form.Item noStyle shouldUpdate>
                    {() =>
                      form.getFieldValue(['steps', item.name, 'kind']) === 'copy_role' ? (
                        <Flex gap={12} wrap>
                          <Form.Item label={t('The role to copy')} name={[item.name, 'source']} rules={[{ required: true, message: t('Required') }]}>
                            <Input placeholder="{{source}}" style={{ width: 220 }} dir="ltr" />
                          </Form.Item>
                          <Form.Item label={t('New role')} name={[item.name, 'name']} rules={[{ required: true, message: t('Required') }]}>
                            <Input placeholder="{{role}}" style={{ width: 220 }} dir="ltr" />
                          </Form.Item>
                          <Form.Item label={t('Index patterns')} name={[item.name, 'patterns']} rules={[{ required: true, message: t('Required') }]}>
                            <Input placeholder="{{patterns}}" style={{ width: 220 }} dir="ltr" />
                          </Form.Item>
                        </Flex>
                      ) : (
                        <>
                          <Flex gap={12} wrap>
                            <Form.Item label={t('Method')} name={[item.name, 'method']} initialValue="PUT">
                              <Select options={['PUT', 'POST', 'GET'].map((m) => ({ value: m, label: m }))} style={{ width: 100 }} />
                            </Form.Item>
                            <Form.Item label={t('Path')} name={[item.name, 'path']} style={{ flex: 1, minWidth: 260 }} rules={[{ required: true, message: t('Required') }]}>
                              <Input placeholder="_security/role/{{role}}" dir="ltr" />
                            </Form.Item>
                          </Flex>
                          <Form.Item
                            label={t('Body (JSON)')}
                            name={[item.name, 'body']}
                            rules={[
                              {
                                validator: async (_, value: string | undefined) => {
                                  if (!value?.trim()) return
                                  try {
                                    JSON.parse(value)
                                  } catch (error) {
                                    throw new Error(t('Not valid JSON: {error}', { error: error instanceof Error ? error.message : String(error) }))
                                  }
                                },
                              },
                            ]}
                          >
                            <Input.TextArea dir="ltr" autoSize={{ minRows: 4, maxRows: 24 }} style={{ fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace', fontSize: 12 }} />
                          </Form.Item>
                        </>
                      )
                    }
                  </Form.Item>
                </Card>
              ))}
              <Button icon={<PlusOutlined />} onClick={() => add({ kind: 'request', method: 'PUT', path: '', body: '' })} style={{ alignSelf: 'start' }}>
                {t('Add a step')}
              </Button>
            </Flex>
          )}
        </Form.List>

        {save.isError && <Alert type="error" showIcon title={save.error.message} style={{ marginTop: 12 }} />}
        <Flex gap={8} style={{ marginTop: 16 }}>
          <Button type="primary" htmlType="submit" loading={save.isPending}>
            {t('Save')}
          </Button>
          <Button onClick={() => navigate(slug ? `/admin/automations/${slug}` : '/admin/automations')}>{t('Cancel')}</Button>
        </Flex>
      </Form>
    </Flex>
  )
}
