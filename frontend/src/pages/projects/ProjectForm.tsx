import { MinusCircleOutlined, PlusOutlined } from '@ant-design/icons'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Drawer, Flex, Form, Input, Select, Space } from 'antd'
import { useEffect } from 'react'

import { api, type Project, unwrap } from '../../api/client'
import { GroupSelect } from '../admin/DirectoryPage'
import { msg, t, tOptions } from '../../i18n'

interface Values {
  slug: string
  name: string
  team?: string
  description?: string
  criticality: string
  classification: string
  aliases: string[]
  directory_groups: string[]
  contacts: { role: string; name: string; email?: string; phone?: string }[]
}

const CRITICALITY = [
  { value: 'low', label: msg('low') },
  { value: 'medium', label: msg('medium') },
  { value: 'high', label: msg('high') },
  { value: 'critical', label: msg('critical') },
]
const CLASSIFICATION = [
  { value: 'public', label: msg('public') },
  { value: 'internal', label: msg('internal') },
  { value: 'confidential', label: msg('confidential') },
  { value: 'restricted', label: msg('restricted') },
]
const CONTACT_ROLES = [
  { value: 'lead', label: msg('Team lead') },
  { value: 'technical', label: msg('Technical contact') },
  { value: 'on_call', label: msg('On call') },
  { value: 'other', label: msg('Other') },
]

/** Create a project (with a suggested slug) or edit one. */
export function ProjectForm({
  open,
  project,
  suggestedSlug,
  onClose,
  onSaved,
}: {
  open: boolean
  project?: Project | null
  suggestedSlug?: string
  onClose: () => void
  onSaved?: (project: Project) => void
}) {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [form] = Form.useForm<Values>()

  useEffect(() => {
    if (!open) return
    form.resetFields()
    form.setFieldsValue(
      project
        ? {
            slug: project.slug,
            name: project.name,
            team: project.team ?? undefined,
            description: project.description ?? undefined,
            criticality: project.criticality,
            classification: project.classification,
            aliases: project.aliases,
            directory_groups: project.directory_groups,
            contacts: project.contacts as Values['contacts'],
          }
        : { slug: suggestedSlug, name: suggestedSlug ? suggestedSlug.replace(/[-_.]/g, ' ') : undefined,
            criticality: 'medium', classification: 'internal', aliases: [], directory_groups: [], contacts: [] },
    )
  }, [open, project, suggestedSlug, form])

  const save = useMutation({
    mutationFn: async (values: Values) => {
      const fields = {
        name: values.name,
        team: values.team || null,
        description: values.description || null,
        criticality: values.criticality as 'medium',
        classification: values.classification as 'internal',
        aliases: values.aliases ?? [],
        directory_groups: values.directory_groups ?? [],
        contacts: (values.contacts ?? []).map((c) => ({ ...c, role: c.role as 'lead', email: c.email || null, phone: c.phone || null })),
      }
      return project
        ? unwrap(await api.PATCH('/api/projects/{project_id}', { params: { path: { project_id: project.id } }, body: fields }))
        : unwrap(await api.POST('/api/projects', { body: { slug: values.slug, ...fields } }))
    },
    onSuccess: (saved) => {
      void message.success(project ? t('Project saved') : t('Project {slug} created', { slug: saved.slug }))
      void queryClient.invalidateQueries({ queryKey: ['projects'] })
      void queryClient.invalidateQueries({ queryKey: ['project'] })
      void queryClient.invalidateQueries({ queryKey: ['unowned'] })
      void queryClient.invalidateQueries({ queryKey: ['families'] })
      onSaved?.(saved)
      onClose()
    },
  })

  return (
    <Drawer open={open} onClose={onClose} size="large" title={project ? t('Edit {name}', { name: project.name }) : t('New project')}
      extra={<Button type="primary" loading={save.isPending} onClick={() => form.submit()}>{project ? t('Save') : t('Create')}</Button>}>
      {save.isError && <Alert type="error" showIcon title={save.error.message} style={{ marginBottom: 16 }} />}
      <Form<Values> form={form} layout="vertical" onFinish={(values) => save.mutate(values)}>
        <Flex gap={12}>
          <Form.Item label={t('Short name')} name="slug" style={{ flex: 1 }}
            rules={[{ required: true, pattern: /^[a-z0-9][a-z0-9-]{0,62}$/, message: t('Lowercase letters, digits and dashes') }]}
            extra={t('Used in _meta.project, role and index names. Cannot be changed later.')}>
            <Input disabled={Boolean(project)} placeholder={t('payments')} />
          </Form.Item>
          <Form.Item label={t('Name')} name="name" style={{ flex: 1 }} rules={[{ required: true, message: t('Enter a name') }]}>
            <Input placeholder={t('Payments API')} />
          </Form.Item>
        </Flex>
        <Flex gap={12}>
          <Form.Item label={t('Team / unit')} name="team" style={{ flex: 1 }}>
            <Input placeholder={t('Payments')} />
          </Form.Item>
          <Form.Item label={t('Criticality')} name="criticality" style={{ width: 160 }}>
            <Select options={tOptions(CRITICALITY)} />
          </Form.Item>
          <Form.Item label={t('Data classification')} name="classification" style={{ width: 180 }}>
            <Select options={tOptions(CLASSIFICATION)} />
          </Form.Item>
        </Flex>
        <Form.Item label={t('What it is for')} name="description">
          <Input.TextArea rows={2} />
        </Form.Item>
        <Form.Item label={t('Other names')} name="aliases"
          extra={t("Names the team's objects use besides the short name (in _meta, role or index names). Press Enter after each.")}>
          <Select mode="tags" open={false} tokenSeparators={[',', ' ']} placeholder={t('pay, payments-team')} />
        </Form.Item>
        <Form.Item label={t('AD groups')} name="directory_groups"
          extra={t('Members of these groups belong to the project when they sign in with AD (and become developers if they have no other role).')}>
          <GroupSelect mode="tags" placeholder={t('ES-Payments')} />
        </Form.Item>
        <Form.List name="contacts">
          {(fields, { add, remove }) => (
            <Form.Item label={t('Contacts')}>
              <Flex vertical gap={8}>
                {fields.map((field) => (
                  <Space key={field.key} align="baseline" wrap>
                    <Form.Item name={[field.name, 'role']} noStyle initialValue="technical">
                      <Select options={tOptions(CONTACT_ROLES)} style={{ width: 160 }} />
                    </Form.Item>
                    <Form.Item name={[field.name, 'name']} noStyle rules={[{ required: true, message: t('Name') }]}>
                      <Input placeholder={t('Name')} style={{ width: 170 }} />
                    </Form.Item>
                    <Form.Item name={[field.name, 'email']} noStyle>
                      <Input placeholder={t('Email')} style={{ width: 200 }} />
                    </Form.Item>
                    <Form.Item name={[field.name, 'phone']} noStyle>
                      <Input placeholder={t('Phone')} style={{ width: 130 }} />
                    </Form.Item>
                    <MinusCircleOutlined onClick={() => remove(field.name)} aria-label={t('Remove contact')} />
                  </Space>
                ))}
                <Button icon={<PlusOutlined />} onClick={() => add({ role: 'technical' })} style={{ alignSelf: 'flex-start' }}>{t('Add contact')}</Button>
              </Flex>
            </Form.Item>
          )}
        </Form.List>
      </Form>
    </Drawer>
  )
}
