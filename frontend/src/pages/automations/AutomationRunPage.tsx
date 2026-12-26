import { CopyOutlined, DownloadOutlined, EditOutlined, ExperimentOutlined, HistoryOutlined, PlayCircleOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, AutoComplete, Button, Card, Flex, Form, Input, InputNumber, Select, Skeleton, Tag, Typography } from 'antd'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import { api, ApiError, type Automation, type AutomationField, type AutomationStepResult, errorMessage, unwrap } from '../../api/client'
import { forgetAccount, keepAccount } from '../../auth/applyAccount'
import { type ApplyChoice, ApplyAccountModal } from '../../components/ApplyAccountModal'
import { KeysModal, type NewKey } from '../../components/KeysModal'
import { t } from '../../i18n'
import { StepsTable } from './shared'

type Values = Record<string, string | number | string[] | null | undefined>
interface RunForm {
  cluster_id?: number
  values: Values
}

/** A 422 that names the fields whose values are wrong. */
class FieldProblems extends Error {
  constructor(readonly fields: Record<string, string>) {
    super(Object.values(fields).join('; '))
  }
}

async function send<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const result = await call
  if (result.response.status === 422 && result.error && typeof result.error === 'object' && 'detail' in result.error) {
    const detail = (result.error as { detail: unknown }).detail
    if (detail && typeof detail === 'object' && 'fields' in detail) throw new FieldProblems((detail as { fields: Record<string, string> }).fields)
  }
  if (!result.response.ok) throw new ApiError(result.response.status, errorMessage(result.error, result.response))
  return result.data as T
}

function download(filename: string, content: string) {
  const url = URL.createObjectURL(new Blob([content], { type: 'text/plain' }))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}

/** A field's first value: the one in the address (?v.<key>=..., from the Troubleshooting page), else its default. */
function initial(field: AutomationField, given?: string | null): string | number | string[] | undefined {
  const value = field.kind === 'secret' ? field.default : (given ?? field.default) // a password never comes in a link
  if (value === null || value === undefined || value === '') return field.kind === 'patterns' ? [] : undefined
  if (field.kind === 'patterns') return value.split(/[\s,]+/).filter(Boolean)
  if (field.kind === 'number') return Number(value)
  return value
}

/** The input for one field; an element, not a component, so the form item binds its value to it. */
function fieldInput(field: AutomationField, roles: string[]) {
  switch (field.kind) {
    case 'patterns':
      return <Select mode="tags" tokenSeparators={[',', ' ']} open={false} suffixIcon={null} placeholder="orders-*, orders-archive-*" />
    case 'number':
      return <InputNumber min={0} style={{ width: 160 }} />
    case 'choice':
      return <Select options={(field.options ?? []).map((option) => ({ value: option, label: option }))} style={{ maxWidth: 360 }} />
    case 'role':
      return (
        <AutoComplete
          options={roles.map((role) => ({ value: role }))}
          filterOption={(input, option) => (option?.value ?? '').toLowerCase().includes(input.toLowerCase())}
          style={{ maxWidth: 360 }}
          placeholder={t('A role on this cluster')}
        />
      )
    case 'group':
      return <Input placeholder="CN=ES-Orders-Read,OU=Groups,DC=example,DC=local" dir="ltr" />
    case 'secret':
      return <Input.Password autoComplete="new-password" style={{ maxWidth: 360 }} />
    default:
      return <Input dir="auto" style={field.kind === 'name' ? { maxWidth: 360 } : undefined} />
  }
}

/** Runs one automation on a cluster: fill the fields in, dry run, then apply (or download the script). */
export function AutomationRunPage() {
  const { slug = '' } = useParams()
  const [params] = useSearchParams()
  const navigate = useNavigate()
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [form] = Form.useForm<RunForm>()
  const clusterId = Form.useWatch('cluster_id', form)
  const [steps, setSteps] = useState<AutomationStepResult[] | null>(null)
  const [status, setStatus] = useState<string | null>(null)
  const [applying, setApplying] = useState(false)
  const [keys, setKeys] = useState<NewKey[]>([])

  const automation = useQuery({
    queryKey: ['automation', slug],
    queryFn: async (): Promise<Automation> => unwrap(await api.GET('/api/automations/{slug}', { params: { path: { slug } } })),
  })
  const fleet = useQuery({ queryKey: ['fleet'], queryFn: async () => unwrap(await api.GET('/api/fleet')) })
  const needsRoles = automation.data?.fields?.some((field) => field.kind === 'role') ?? false
  const roles = useQuery({
    queryKey: ['automation-roles', clusterId],
    enabled: needsRoles && !!clusterId,
    queryFn: async (): Promise<string[]> => unwrap(await api.GET('/api/automations/roles', { params: { query: { cluster_id: clusterId ?? 0 } } })),
  })
  const clusters = (fleet.data ?? []).flatMap((env) =>
    env.clusters.filter((c) => c.enabled).map((c) => ({ value: c.id, label: c.name === env.name ? c.name : `${c.name} · ${env.name}` })),
  )
  const clusterName = clusters.find((c) => c.value === clusterId)?.label ?? ''
  const only = clusters.length === 1 ? clusters[0]?.value : undefined
  useEffect(() => {
    // One cluster in this environment's portal: it is the one.
    if (only !== undefined && form.getFieldValue('cluster_id') === undefined) form.setFieldValue('cluster_id', only)
  }, [only, form])

  const request = (): { cluster_id: number; values: Record<string, string> } => {
    const { cluster_id, values } = form.getFieldsValue(true) as RunForm
    const out: Record<string, string> = {}
    for (const field of automation.data?.fields ?? []) {
      const value = values?.[field.key]
      out[field.key] = Array.isArray(value) ? value.join(',') : value === null || value === undefined ? '' : String(value)
    }
    return { cluster_id: cluster_id ?? 0, values: out }
  }
  const showProblems = (error: Error) => {
    if (error instanceof FieldProblems) form.setFields(Object.entries(error.fields).map(([key, problem]) => ({ name: ['values', key], errors: [problem] })))
  }

  const check = useMutation({
    mutationFn: async () => send(api.POST('/api/automations/{slug}/check', { params: { path: { slug } }, body: request() })),
    onSuccess: (result) => {
      setSteps(result.steps)
      setStatus(null)
    },
    onError: showProblems,
  })
  const apply = useMutation({
    mutationFn: async ({ account }: ApplyChoice) =>
      send(api.POST('/api/automations/{slug}/apply', { params: { path: { slug } }, body: { ...request(), account } })),
    onError: (error) => {
      showProblems(error)
      if (error instanceof ApiError && error.status === 400 && clusterId) forgetAccount(clusterId)
    },
    onSuccess: (result, { account, keep }) => {
      if (keep && clusterId) keepAccount(clusterId, account)
      setApplying(false)
      setSteps(result.steps)
      setStatus(result.status)
      setKeys(result.keys)
      void message[result.status === 'applied' ? 'success' : 'error'](result.status === 'applied' ? t('Applied') : t('A step failed: the steps after it did not run'))
      void queryClient.invalidateQueries({ queryKey: ['automation-runs'] })
      void queryClient.invalidateQueries({ queryKey: ['automations'] })
    },
  })
  const script = useMutation({
    mutationFn: async () => send(api.POST('/api/automations/{slug}/script', { params: { path: { slug } }, body: request() })),
    onSuccess: (result) => download(result.filename, result.content),
    onError: showProblems,
  })
  const copy = useMutation({
    mutationFn: async () => unwrap(await api.POST('/api/automations/{slug}/copy', { params: { path: { slug } } })),
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: ['automations'] })
      navigate(`/admin/automations/${created.slug}/edit`)
    },
  })

  if (automation.isPending) return <Skeleton active />
  if (automation.isError) return <Alert type="error" showIcon title={automation.error.message} />
  const a = automation.data
  const busy = check.isPending || apply.isPending || script.isPending
  const error = [check.error, script.error, copy.error].find((e) => e && !(e instanceof FieldProblems))
  const counts = (steps ?? []).reduce<Record<string, number>>((all, step) => ({ ...all, [step.action ?? '']: (all[step.action ?? ''] ?? 0) + 1 }), {})
  const nothingToDo = steps !== null && !status && steps.every((step) => step.action === 'unchanged')

  return (
    <Flex vertical gap={12} style={{ maxWidth: 1100 }}>
      <Flex justify="space-between" align="start" wrap gap={8}>
        <Flex vertical gap={4} style={{ flex: 1, minWidth: 0 }}>
          <Flex gap={8} align="center" wrap>
            <Typography.Title level={3} style={{ margin: 0 }}>
              {a.name}
            </Typography.Title>
            {a.builtin && <Tag>{t('built in')}</Tag>}
          </Flex>
          {a.description && <Typography.Text type="secondary">{a.description}</Typography.Text>}
        </Flex>
        <Flex gap={8} wrap>
          <Link to="/admin/automations?tab=runs">
            <Button icon={<HistoryOutlined />}>{t('Run history')}</Button>
          </Link>
          {a.builtin ? (
            <Button icon={<CopyOutlined />} loading={copy.isPending} onClick={() => copy.mutate()}>
              {t('Copy to change')}
            </Button>
          ) : (
            <Button icon={<EditOutlined />} onClick={() => navigate(`/admin/automations/${slug}/edit`)}>
              {t('Edit')}
            </Button>
          )}
        </Flex>
      </Flex>

      <Card size="small" title={t('What it does')}>
        <ol style={{ margin: 0, paddingInlineStart: 20 }}>
          {a.steps.map((step, n) => (
            <li key={n}>
              {step.title}{' '}
              <Typography.Text type="secondary" code style={{ fontSize: 12 }}>
                {step.kind === 'copy_role' ? `PUT _security/role/${step.name ?? ''}` : `${step.method} ${step.path}`}
              </Typography.Text>
            </li>
          ))}
        </ol>
      </Card>

      <Card size="small">
        <Form
          form={form}
          layout="vertical"
          initialValues={{
            cluster_id: Number(params.get('cluster')) || (clusters.length === 1 ? clusters[0]?.value : undefined),
            values: Object.fromEntries((a.fields ?? []).map((field) => [field.key, initial(field, params.get(`v.${field.key}`))])),
          }}
          onValuesChange={() => {
            setSteps(null)
            setStatus(null)
          }}
          onFinish={() => check.mutate()}
        >
          <Form.Item label={t('Cluster')} name="cluster_id" rules={[{ required: true, message: t('Choose the cluster') }]}>
            <Select options={clusters} loading={fleet.isPending} style={{ maxWidth: 420 }} placeholder={t('Choose the cluster')} />
          </Form.Item>
          {(a.fields ?? []).map((field) => (
            <Form.Item
              key={field.key}
              label={field.label}
              name={['values', field.key]}
              extra={field.help}
              rules={field.required ? [{ required: true, message: t('Required') }] : []}
            >
              {fieldInput(field, roles.data ?? [])}
            </Form.Item>
          ))}
          <Flex gap={8} wrap>
            <Button htmlType="submit" icon={<ExperimentOutlined />} loading={check.isPending} disabled={busy}>
              {t('Dry run')}
            </Button>
            <Button type="primary" icon={<PlayCircleOutlined />} disabled={busy || steps === null || nothingToDo || status === 'applied'} onClick={() => setApplying(true)}>
              {t('Apply…')}
            </Button>
            <Button
              icon={<DownloadOutlined />}
              loading={script.isPending}
              disabled={busy}
              onClick={() => form.validateFields().then(() => script.mutate(), () => undefined)}
            >
              {t('Download script')}
            </Button>
          </Flex>
          <Typography.Paragraph type="secondary" style={{ margin: '8px 0 0' }}>
            {t("The dry run uses the portal's read-only account. Apply needs an account that may make these changes; the script is for Kibana Dev Tools.")}
          </Typography.Paragraph>
        </Form>
      </Card>

      {error && <Alert type="error" showIcon title={error.message} />}
      {steps && (
        <Card
          size="small"
          title={status ? t('Result') : t('Dry run')}
          extra={
            !status && (
              <Typography.Text type="secondary">
                {t('{create} to create, {update} to update, {unchanged} unchanged', {
                  create: counts.create ?? 0,
                  update: counts.update ?? 0,
                  unchanged: counts.unchanged ?? 0,
                })}
              </Typography.Text>
            )
          }
        >
          <Flex vertical gap={8}>
            {nothingToDo && <Alert type="info" showIcon title={t('Nothing to change: the cluster already has all of this.')} />}
            {status === 'failed' && <Alert type="error" showIcon title={t('A step failed: the steps after it did not run')} />}
            {status === 'applied' && <Alert type="success" showIcon title={t('Applied on {cluster}', { cluster: clusterName })} />}
            <StepsTable steps={steps} />
          </Flex>
        </Card>
      )}

      {clusterId ? (
        <ApplyAccountModal
          open={applying}
          clusterId={clusterId}
          title={t('Apply {name} on {cluster}', { name: a.name, cluster: clusterName })}
          description={t('Use an Elasticsearch account that may make these changes (security, templates, lifecycle...). The server uses it for this run only and never stores it. A fresh dry run runs first; steps already as wanted are skipped.')}
          loading={apply.isPending}
          error={apply.isError && !(apply.error instanceof FieldProblems) ? apply.error.message : null}
          onApply={(choice) => apply.mutate(choice)}
          onCancel={() => {
            apply.reset()
            setApplying(false)
          }}
        />
      ) : null}
      <KeysModal keys={keys} onClose={() => setKeys([])} />
    </Flex>
  )
}
