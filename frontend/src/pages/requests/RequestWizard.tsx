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
import { DatasetEditor, NEW_DATASET } from './DatasetEditor'

const CRITICALITY = ['low', 'medium', 'high', 'critical'].map((v) => ({ value: v, label: v }))
const CLASSIFICATION = ['public', 'internal', 'confidential', 'restricted'].map((v) => ({ value: v, label: v }))
const CONTACT_ROLES = [
  { value: 'lead', label: 'Team lead' },
  { value: 'technical', label: 'Technical contact' },
  { value: 'on_call', label: 'On call' },
  { value: 'other', label: 'Other' },
]
const STEPS = ['Project and people', 'Data', 'Access', 'Review and send']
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
  return { title: title?.trim() || form.project?.name || 'New request', form }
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
      <Typography.Text type="secondary">
        What ES Manager would set up (the DBA team can change it). Disk to plan: about {rec.data.disk_gb} GB.
      </Typography.Text>
      <Table
        rowKey="dataset"
        size="small"
        pagination={false}
        dataSource={rec.data.setups}
        scroll={{ x: 640 }}
        columns={[
          { title: 'Dataset', dataIndex: 'dataset' },
          { title: 'Applications use', dataIndex: 'name', render: (v: string) => <Typography.Text code>{v}</Typography.Text> },
          { title: 'Kind', dataIndex: 'kind', render: (v: string) => (v === 'data_stream' ? 'data stream' : 'index + alias') },
          { title: 'Mode', dataIndex: 'index_mode' },
          { title: 'Disk (GB)', key: 'disk', align: 'right', render: (_, s) => s.sizing.disk_gb },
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
      void message.success(`${sent.number} sent to the DBA team`)
      void queryClient.invalidateQueries({ queryKey: ['requests'] })
      void queryClient.invalidateQueries({ queryKey: ['request-counts'] })
      void navigate(`/requests/${sent.id}`)
    },
  })

  if (id && existing.isPending) return <Skeleton active />
  if (existing.isError) return <Alert type="error" showIcon title={existing.error.message} />
  const current = save.data ?? existing.data
  if (current && !EDITABLE.has(current.status)) {
    return (
      <Alert
        type="info"
        showIcon
        title={`${current.number} was sent and can no longer be edited.`}
        action={<Link to={`/requests/${current.id}`}>Open it</Link>}
      />
    )
  }

  return (
    <Flex vertical gap={16}>
      <Breadcrumb items={[{ title: <Link to="/requests">Requests</Link> }, { title: current?.number ?? 'New request' }]} />
      <Typography.Title level={3} style={{ margin: 0 }}>
        {current ? `Edit ${current.number}` : 'New request'}
      </Typography.Title>
      {current?.status === 'changes_requested' && (
        <Alert type="warning" showIcon title="The DBA team asked for changes: see the conversation on the request, change it and send it again." />
      )}
      <Steps current={step} items={STEPS.map((title) => ({ title }))} size="small" responsive />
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
            <Form.Item label="What you need, in a few words" name="title">
              <Input placeholder="Search for the orders service" maxLength={200} />
            </Form.Item>
            <Flex gap={12} wrap>
              <Form.Item
                label="Project short name"
                name={['project', 'slug']}
                style={{ width: 220 }}
                rules={[{ pattern: /^[a-z0-9][a-z0-9-]{0,62}$/, message: 'Lowercase letters, digits and dashes' }]}
                extra="Used in index, role and key names"
              >
                <Input placeholder="orders" />
              </Form.Item>
              <Form.Item label="Project name" name={['project', 'name']} style={{ flex: 1, minWidth: 220 }}>
                <Input placeholder="Orders service" />
              </Form.Item>
              <Form.Item label="Team / unit" name={['project', 'team']} style={{ width: 200 }}>
                <Input placeholder="Checkout" />
              </Form.Item>
            </Flex>
            <Form.Item label="What the project does with Elasticsearch" name={['project', 'description']}>
              <Input.TextArea rows={2} />
            </Form.Item>
            <Flex gap={12} wrap>
              <Form.Item label="How critical" name={['project', 'criticality']} style={{ width: 150 }}>
                <Select options={CRITICALITY} />
              </Form.Item>
              <Form.Item label="Data classification" name={['project', 'classification']} style={{ width: 180 }}>
                <Select options={CLASSIFICATION} />
              </Form.Item>
              <Form.Item label="Holds personal data" name={['project', 'personal_data']} valuePropName="checked">
                <Switch />
              </Form.Item>
              <Form.Item label="Needed by" name="target_date" style={{ width: 170 }}>
                <Input type="date" />
              </Form.Item>
            </Flex>
            <Form.Item
              label="The team's AD groups"
              name={['project', 'directory_groups']}
              extra="Members of these groups join the project in ES Manager when they sign in."
            >
              <GroupSelect mode="tags" placeholder="ES-Orders" />
            </Form.Item>
            <Form.List name={['project', 'contacts']}>
              {(fields, { add, remove }) => (
                <Form.Item label="Contacts">
                  <Flex vertical gap={8}>
                    {fields.map((field) => (
                      <Space key={field.key} align="baseline" wrap>
                        <Form.Item name={[field.name, 'role']} noStyle initialValue="technical">
                          <Select options={CONTACT_ROLES} style={{ width: 160 }} aria-label="Contact role" />
                        </Form.Item>
                        <Form.Item name={[field.name, 'name']} noStyle>
                          <Input placeholder="Name" style={{ width: 170 }} aria-label="Contact name" />
                        </Form.Item>
                        <Form.Item name={[field.name, 'email']} noStyle>
                          <Input placeholder="Email" style={{ width: 200 }} aria-label="Contact email" />
                        </Form.Item>
                        <Form.Item name={[field.name, 'phone']} noStyle>
                          <Input placeholder="Phone" style={{ width: 130 }} aria-label="Contact phone" />
                        </Form.Item>
                        <MinusCircleOutlined onClick={() => remove(field.name)} aria-label="Remove contact" />
                      </Space>
                    ))}
                    <Button icon={<PlusOutlined />} onClick={() => add({ role: 'technical' })} style={{ alignSelf: 'flex-start' }}>
                      Add contact
                    </Button>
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
                <Typography.Text type="secondary">
                  A dataset is one kind of document (for example order events, or customers). Each gets its own index or
                  data stream.
                </Typography.Text>
                {fields.map((field) => (
                  <DatasetEditor key={field.key} form={form} name={field.name} onRemove={() => remove(field.name)} />
                ))}
                <Button icon={<PlusOutlined />} onClick={() => add({ ...NEW_DATASET })} style={{ alignSelf: 'flex-start' }}>
                  Add a dataset
                </Button>
              </Flex>
            )}
          </Form.List>
        </div>

        <div style={{ display: step === 2 ? 'block' : 'none' }}>
          <Card size="small">
            <Form.Item label="An API key for the application that writes" name={['access', 'writer_key']} valuePropName="checked">
              <Switch />
            </Form.Item>
            <Form.Item label="An API key for an application that reads" name={['access', 'reader_key']} valuePropName="checked">
              <Switch />
            </Form.Item>
            <Form.Item
              label="People of the team read the data themselves (Kibana), with their AD accounts"
              name={['access', 'kibana']}
              valuePropName="checked"
            >
              <Switch />
            </Form.Item>
            <Form.Item
              label="Other AD groups that read the data"
              name={['access', 'reader_groups']}
              extra="For example an analytics team. They get read access only."
            >
              <GroupSelect mode="tags" placeholder="ES-Analysts" />
            </Form.Item>
            <Form.Item label="Anything else the DBA team should know" name="notes">
              <Input.TextArea rows={3} />
            </Form.Item>
          </Card>
        </div>

        <div style={{ display: step === 3 ? 'block' : 'none' }}>
          <Card size="small">
            {current && current.missing.length > 0 ? (
              <Alert
                type="warning"
                showIcon
                title="Still missing before you can send it"
                description={
                  <ul style={{ margin: 0, paddingInlineStart: 18 }}>
                    {current.missing.map((m) => (
                      <li key={m}>{m}</li>
                    ))}
                  </ul>
                }
              />
            ) : (
              <Alert type="success" showIcon title="Complete: you can send it to the DBA team." />
            )}
            {current && step === 3 && (
              <div style={{ marginTop: 16 }}>
                <Preview requestId={current.id} />
              </div>
            )}
          </Card>
        </div>
      </Form>

      {submit.isError && <Alert type="error" showIcon title={submit.error.message} />}
      <Flex gap={8} wrap>
        {step > 0 && (
          <Button onClick={() => void goTo(step - 1)} disabled={save.isPending}>
            Back
          </Button>
        )}
        {step < STEPS.length - 1 && (
          <Button type="primary" loading={save.isPending} onClick={() => void goTo(step + 1)}>
            Next
          </Button>
        )}
        <Button
          loading={save.isPending && !submit.isPending}
          onClick={() =>
            void save.mutateAsync().then((saved) => {
              void message.success(`${saved.number} saved as a draft`)
              if (!id) void navigate(`/requests/${saved.id}/edit?step=${step}`, { replace: true })
            })
          }
        >
          Save draft
        </Button>
        {step === STEPS.length - 1 && (
          <Button type="primary" loading={submit.isPending} disabled={Boolean(current?.missing.length)} onClick={() => submit.mutate()}>
            Send for review
          </Button>
        )}
      </Flex>
    </Flex>
  )
}
