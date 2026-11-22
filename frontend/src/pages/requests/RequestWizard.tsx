import { MinusCircleOutlined, PlusOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  App,
  Breadcrumb,
  Button,
  Card,
  Flex,
  Form,
  Input,
  Select,
  Skeleton,
  Space,
  Steps,
  Switch,
  Table,
  Typography,
} from 'antd'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { api, type OnboardingRequest, type Recommendation, type RequestFormData, unwrap } from '../../api/client'
import { GroupSelect } from '../admin/DirectoryPage'
import { ChangesCard, RetireForm } from './ChangeRetire'
import { DatasetEditor, NEW_DATASET } from './DatasetEditor'
import { msg, t, tOptions } from '../../i18n'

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
const STEPS = [msg('Project and people'), msg('Data'), msg('Access'), msg('Review and send')]
const EDITABLE = new Set(['draft', 'changes_requested'])

type Values = { title: string } & Record<string, unknown>

/** Drops empty answers, so the server's defaults apply to them. */
function clean(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(clean).filter((v) => v !== undefined)
  if (value && typeof value === 'object') {
    const out: Record<string, unknown> = {}
    for (const [key, v] of Object.entries(value)) {
      const c = clean(v)
      if (c !== undefined && c !== null && c !== '') out[key] = c
    }
    return out
  }
  return value
}

function toBody(values: Values): { title: string; form: RequestFormData } {
  const { title, ...rest } = values
  const form = clean(rest) as RequestFormData & { datasets?: { fields?: { path?: string }[] }[] }
  form.datasets = (form.datasets ?? []).map((d) => ({ ...d, fields: (d.fields ?? []).filter((f) => f?.path) }))
  if (form.project?.contacts) form.project.contacts = form.project.contacts.filter((c) => c?.name)
  return { title: title?.trim() || form.project?.name || t('New request'), form }
}

function Preview({ requestId }: { requestId: number }) {
  const rec = useQuery({
    queryKey: ['recommendation', requestId, 'preview'],
    queryFn: async (): Promise<Recommendation> =>
      unwrap(await api.POST('/api/requests/{request_id}/recommendation', { params: { path: { request_id: requestId } }, body: {} })),
  })
  if (rec.isPending) return <Skeleton active />
  if (rec.isError) return <Alert type="warning" showIcon title={rec.error.message} />
  return (
    <Flex vertical gap={8}>
      <Typography.Text type="secondary">{t('What ES Manager would set up (the DBA team can change it). Disk to plan: about {disk_gb} GB.', { disk_gb: rec.data.disk_gb })}</Typography.Text>
      <Table
        rowKey="dataset"
        size="small"
        pagination={false}
        dataSource={rec.data.setups}
        scroll={{ x: 640 }}
        columns={[
          { title: t('Dataset'), dataIndex: 'dataset' },
          { title: t('Applications use'), dataIndex: 'name', render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
          { title: t('Kind'), dataIndex: 'kind', render: (v: string) => (v === 'data_stream' ? t('data stream') : t('index + alias')) },
          { title: t('Mode'), dataIndex: 'index_mode' },
          { title: t('Disk (GB)'), key: 'disk', align: 'right', render: (_, s) => s.sizing.disk_gb },
        ]}
      />
    </Flex>
  )
}

/** A request for Elasticsearch, step by step. Every Next saves the draft. */
export function RequestWizard() {
  const { requestId } = useParams()
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { message } = App.useApp()
  const [form] = Form.useForm<Values>()
  const id = requestId ? Number(requestId) : null
  const step = Math.min(Number(params.get('step') ?? 0) || 0, STEPS.length - 1)
  const [loadedId, setLoadedId] = useState<number | null>(null)

  const existing = useQuery({
    queryKey: ['request', id],
    enabled: id !== null,
    queryFn: async (): Promise<OnboardingRequest> =>
      unwrap(await api.GET('/api/requests/{request_id}', { params: { path: { request_id: id ?? 0 } } })),
  })
  useEffect(() => {
    if (existing.data && loadedId !== existing.data.id) {
      form.setFieldsValue({ title: existing.data.title, ...(existing.data.form as Record<string, unknown>) })
      setLoadedId(existing.data.id)
    }
  }, [existing.data, loadedId, form])

  const save = useMutation({
    mutationFn: async (): Promise<OnboardingRequest> => {
      const body = toBody(form.getFieldsValue(true))
      return id
        ? unwrap(await api.PUT('/api/requests/{request_id}', { params: { path: { request_id: id } }, body }))
        : unwrap(await api.POST('/api/requests', { body }))
    },
    onSuccess: (saved) => {
      queryClient.setQueryData(['request', saved.id], saved)
      void queryClient.invalidateQueries({ queryKey: ['requests'] })
      void queryClient.invalidateQueries({ queryKey: ['recommendation', saved.id] })
    },
  })

  const goTo = async (next: number) => {
    const saved = await save.mutateAsync()
    if (!id) {
      void navigate(`/requests/${saved.id}/edit?step=${next}`, { replace: true })
    } else {
      setParams({ step: String(next) }, { replace: true })
    }
  }

  const submit = useMutation({
    mutationFn: async () => {
      const saved = await save.mutateAsync()
      return unwrap(
        await api.POST('/api/requests/{request_id}/transition', {
          params: { path: { request_id: saved.id } },
          body: { action: 'submit' },
        }),
      )
    },
    onSuccess: (sent) => {
      void message.success(t('{number} sent to the DBA team', { number: sent.number }))
      void queryClient.invalidateQueries({ queryKey: ['requests'] })
      void queryClient.invalidateQueries({ queryKey: ['request-counts'] })
      void navigate(`/requests/${sent.id}`)
    },
  })

  if (id && existing.isPending) return <Skeleton active />
  if (existing.isError) return <Alert type="error" showIcon title={existing.error.message} />
  const current = save.data ?? existing.data
  if (current?.kind === 'retire' && EDITABLE.has(current.status)) return <RetireForm request={current} />
  if (current && !EDITABLE.has(current.status)) {
    return (
      <Alert
        type="info"
        showIcon
        title={t('{number} was sent and can no longer be edited.', { number: current.number })}
        action={<Link to={`/requests/${current.id}`}>{t('Open it')}</Link>}
      />
    )
  }

  return (
    <Flex vertical gap={16}>
      <Breadcrumb items={[{ title: <Link to="/requests">{t('Requests')}</Link> }, { title: current?.number ?? t('New request') }]} />
      <Typography.Title level={3} style={{ margin: 0 }}>
        {current ? t('Edit {name}', { name: current.number }) : t('New request')}
      </Typography.Title>
      {current?.kind === 'change' && (
        <Alert
          type="info"
          showIcon
          title={t('A change to {project}', { project: current.project_slug ?? '' })}
          description={t('It starts from what is set up now ({number}). Change what you need, then send it: the DBA team sees exactly what changes.', { number: current.base_number ?? '–' })}
        />
      )}
      {current?.status === 'changes_requested' && (
        <Alert type="warning" showIcon title={t('The DBA team asked for changes: see the conversation on the request, change it and send it again.')} />
      )}
      <div data-tour="request-steps">
        <Steps current={step} items={STEPS.map((title) => ({ title: t(title) }))} size="small" responsive />
      </div>
      {save.isError && <Alert type="error" showIcon title={save.error.message} />}

      <Form<Values>
        form={form}
        layout="vertical"
        initialValues={{
          project: { criticality: 'medium', classification: 'internal', contacts: [{ role: 'lead' }], directory_groups: [] },
          datasets: [NEW_DATASET],
          access: { writer_key: true, reader_key: false, kibana: true, reader_groups: [] },
        }}
      >
        <div style={{ display: step === 0 ? 'block' : 'none' }}>
          <Card size="small">
            <Form.Item label={t('What you need, in a few words')} name="title">
              <Input data-tour="request-title" placeholder={t('Search for the orders service')} maxLength={200} />
            </Form.Item>
            <Flex gap={12} wrap>
              <Form.Item
                label={t('Project short name')}
                name={['project', 'slug']}
                style={{ width: 220 }}
                rules={[{ pattern: /^[a-z0-9][a-z0-9-]{0,62}$/, message: t('Lowercase letters, digits and dashes') }]}
                extra={t('Used in index, role and key names')}
              >
                <Input data-tour="request-slug" placeholder={t('orders')} disabled={current?.kind === 'change'} />
              </Form.Item>
              <Form.Item label={t('Project name')} name={['project', 'name']} style={{ flex: 1, minWidth: 220 }}>
                <Input placeholder={t('Orders service')} />
              </Form.Item>
              <Form.Item label={t('Team / unit')} name={['project', 'team']} style={{ width: 200 }}>
                <Input placeholder={t('Checkout')} />
              </Form.Item>
            </Flex>
            <Form.Item label={t('What the project does with Elasticsearch')} name={['project', 'description']}>
              <Input.TextArea rows={2} />
            </Form.Item>
            <Flex gap={12} wrap>
              <Form.Item label={t('How critical')} name={['project', 'criticality']} style={{ width: 150 }}>
                <Select options={tOptions(CRITICALITY)} />
              </Form.Item>
              <Form.Item label={t('Data classification')} name={['project', 'classification']} style={{ width: 180 }}>
                <Select options={tOptions(CLASSIFICATION)} />
              </Form.Item>
              <Form.Item label={t('Holds personal data')} name={['project', 'personal_data']} valuePropName="checked">
                <Switch />
              </Form.Item>
              <Form.Item label={t('Needed by')} name="target_date" style={{ width: 170 }}>
                <Input type="date" />
              </Form.Item>
            </Flex>
            <div data-tour="request-groups">
              <Form.Item
                label={t("The team's AD groups")}
                name={['project', 'directory_groups']}
                extra={t('Members of these groups join the project in ES Manager when they sign in.')}
              >
                <GroupSelect mode="tags" placeholder={t('ES-Orders')} />
              </Form.Item>
            </div>
            <Form.List name={['project', 'contacts']}>
              {(fields, { add, remove }) => (
                <Form.Item label={t('Contacts')} data-tour="request-contacts">
                  <Flex vertical gap={8}>
                    {fields.map((field) => (
                      <Space key={field.key} align="baseline" wrap>
                        <Form.Item name={[field.name, 'role']} noStyle initialValue="technical">
                          <Select options={tOptions(CONTACT_ROLES)} style={{ width: 160 }} aria-label={t('Contact role')} />
                        </Form.Item>
                        <Form.Item name={[field.name, 'name']} noStyle>
                          <Input placeholder={t('Name')} style={{ width: 170 }} aria-label={t('Contact name')} />
                        </Form.Item>
                        <Form.Item name={[field.name, 'email']} noStyle>
                          <Input placeholder={t('Email')} style={{ width: 200 }} aria-label={t('Contact email')} />
                        </Form.Item>
                        <Form.Item name={[field.name, 'phone']} noStyle>
                          <Input placeholder={t('Phone')} style={{ width: 130 }} aria-label={t('Contact phone')} />
                        </Form.Item>
                        <MinusCircleOutlined onClick={() => remove(field.name)} aria-label={t('Remove contact')} />
                      </Space>
                    ))}
                    <Button icon={<PlusOutlined />} onClick={() => add({ role: 'technical' })} style={{ alignSelf: 'flex-start' }}>{t('Add contact')}</Button>
                  </Flex>
                </Form.Item>
              )}
            </Form.List>
          </Card>
        </div>

        <div style={{ display: step === 1 ? 'block' : 'none' }}>
          <Form.List name="datasets">
            {(fields, { add, remove }) => (
              <Flex vertical gap={12}>
                <Typography.Text type="secondary">{t('A dataset is one kind of document (for example order events, or customers). Each gets its own index or data stream.')}</Typography.Text>
                {fields.map((field) => (
                  <DatasetEditor
                    key={field.key}
                    form={form}
                    name={field.name}
                    onRemove={() => remove(field.name)}
                    locked={current?.locked_datasets ?? []}
                  />
                ))}
                <Button data-tour="dataset-add" icon={<PlusOutlined />} onClick={() => add({ ...NEW_DATASET })} style={{ alignSelf: 'flex-start' }}>{t('Add a dataset')}</Button>
              </Flex>
            )}
          </Form.List>
        </div>

        <div style={{ display: step === 2 ? 'block' : 'none' }}>
          <Card size="small">
            <div data-tour="access-keys">
              <Form.Item label={t('An API key for the application that writes')} name={['access', 'writer_key']} valuePropName="checked">
                <Switch />
              </Form.Item>
              <Form.Item label={t('An API key for an application that reads')} name={['access', 'reader_key']} valuePropName="checked">
                <Switch />
              </Form.Item>
              {current?.kind === 'change' && (
                <Form.Item
                  label={t('New API keys')}
                  name={['access', 'new_keys']}
                  valuePropName="checked"
                  extra={t('Make new keys for the applications. The keys you have stay valid until they expire or the DBA team invalidates them.')}
                >
                  <Switch />
                </Form.Item>
              )}
            </div>
            <div data-tour="access-people">
              <Form.Item
                label={t('People of the team read the data themselves (Kibana), with their AD accounts')}
                name={['access', 'kibana']}
                valuePropName="checked"
              >
                <Switch />
              </Form.Item>
              <Form.Item
                label={t('Other AD groups that read the data')}
                name={['access', 'reader_groups']}
                extra={t('For example an analytics team. They get read access only.')}
              >
                <GroupSelect mode="tags" placeholder={t('ES-Analysts')} />
              </Form.Item>
            </div>
            <div data-tour="access-notes">
              <Form.Item label={t('Anything else the DBA team should know')} name="notes">
                <Input.TextArea rows={3} />
              </Form.Item>
            </div>
          </Card>
        </div>

        <div style={{ display: step === 3 ? 'block' : 'none' }}>
          <Card size="small">
            <div data-tour="review-missing">
            {current && current.missing.length > 0 ? (
              <Alert
                type="warning"
                showIcon
                title={t('Still missing before you can send it')}
                description={
                  <ul style={{ margin: 0, paddingInlineStart: 18 }}>
                    {current.missing.map((m) => (
                      <li key={m}>{m}</li>
                    ))}
                  </ul>
                }
              />
            ) : (
              <Alert type="success" showIcon title={t('Complete: you can send it to the DBA team.')} />
            )}
            </div>
            {current?.kind === 'change' && step === 3 && (
              <div style={{ marginTop: 16 }}>
                <ChangesCard request={current} />
              </div>
            )}
            {current && step === 3 && (
              <div style={{ marginTop: 16 }} data-tour="review-setup">
                <Preview requestId={current.id} />
              </div>
            )}
          </Card>
        </div>
      </Form>

      {submit.isError && <Alert type="error" showIcon title={submit.error.message} />}
      <Flex gap={8} wrap>
        {step > 0 && (
          <Button onClick={() => void goTo(step - 1)} disabled={save.isPending}>{t('Back')}</Button>
        )}
        {step < STEPS.length - 1 && (
          <Button type="primary" data-tour="request-next" loading={save.isPending} onClick={() => void goTo(step + 1)}>{t('Next')}</Button>
        )}
        <Button
          loading={save.isPending && !submit.isPending}
          onClick={() =>
            void save.mutateAsync().then((saved) => {
              void message.success(t('{number} saved as a draft', { number: saved.number }))
              if (!id) void navigate(`/requests/${saved.id}/edit?step=${step}`, { replace: true })
            })
          }
        >{t('Save draft')}</Button>
        {step === STEPS.length - 1 && (
          <Button type="primary" data-tour="review-send" loading={submit.isPending} disabled={Boolean(current?.missing.length)} onClick={() => submit.mutate()}>{t('Send for review')}</Button>
        )}
      </Flex>
    </Flex>
  )
}
