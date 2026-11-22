import { FileTextOutlined, StopOutlined, SwapOutlined, WarningFilled } from '@ant-design/icons'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  App,
  Breadcrumb,
  Button,
  Card,
  Col,
  Descriptions,
  Flex,
  Form,
  Input,
  InputNumber,
  Popconfirm,
  Result,
  Row,
  Segmented,
  Select,
  Skeleton,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
} from 'antd'
import { useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'

import {
  type AdminUser,
  api,
  ApiError,
  type ChangeEvent,
  type Credential,
  type Family,
  type OwnershipRule,
  type ProjectDetail,
  type ProjectMember,
  unwrap,
} from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { KindTag, ModeTag } from '../../components/CatalogTags'
import { FindingList } from '../../components/Findings'
import { ClassificationTag, CriticalityTag } from '../../components/ProjectTags'
import { SeverityTag } from '../../components/StatusTags'
import { ChartCard, type RangeName, RangeSelect, type SeriesResponse } from '../../components/TimeSeriesChart'
import { STATUS } from '../../theme/viz'
import { ago, bytes, count, dateTime, rate } from '../../utils/format'
import { ProjectForm } from './ProjectForm'
import { msg, t } from '../../i18n'
import { roleLabel } from '../../i18n/Switches'

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <Card size="small">
      <Typography.Text type="secondary">{label}</Typography.Text>
      <div style={{ fontSize: 22, fontWeight: 600 }}>{value}</div>
    </Card>
  )
}

function Growth({ projectId }: { projectId: number }) {
  const [range, setRange] = useState<RangeName>('7d')
  const metrics = useQuery({
    queryKey: ['project-metrics', projectId, range],
    queryFn: async (): Promise<SeriesResponse> =>
      unwrap(
        await api.GET('/api/projects/{project_id}/metrics', { params: { path: { project_id: projectId }, query: { range } } }),
      ) as unknown as SeriesResponse,
    placeholderData: keepPreviousData,
  })
  return (
    <Flex vertical gap={12}>
      <RangeSelect value={range} onChange={setRange} />
      <ChartCard title={t('Size on disk (all index patterns)')} area data={metrics.data} fetching={metrics.isFetching} format={bytes}
        lines={[{ field: 'store.bytes', name: t('Size') }]} />
      <ChartCard title={t('Documents')} data={metrics.data} fetching={metrics.isFetching} format={count}
        lines={[{ field: 'docs.count', name: t('Documents') }]} />
      <ChartCard title={t('Indexing rate (documents/s)')} data={metrics.data} fetching={metrics.isFetching} format={rate}
        lines={[{ field: 'indexing.rate', name: t('Indexing') }]} />
    </Flex>
  )
}

function Patterns({ families }: { families: Family[] }) {
  const { hasRole } = useAuth()
  return (
    <Table<Family>
      rowKey="id"
      size="middle"
      dataSource={families}
      pagination={{ pageSize: 25, hideOnSinglePage: true }}
      scroll={{ x: 900 }}
      locale={{ emptyText: t('This project owns no index pattern yet: add a rule, or assign patterns from Projects → Unowned.') }}
      columns={[
        {
          title: t('Index pattern'),
          key: 'name',
          render: (_, f) => (
            <Flex vertical gap={2}>
              <Link to={`/catalog/families/${f.id}`}>{f.name}</Link>
              <Flex gap={2}>
                <KindTag kind={f.kind} />
                <ModeTag mode={f.index_mode} />
              </Flex>
            </Flex>
          ),
        },
        {
          title: t('Cluster'),
          key: 'cluster',
          render: (_, f) =>
            hasRole('viewer') ? <Link to={`/clusters/${f.cluster_id}`}>{f.cluster}</Link> : f.cluster,
        },
        { title: t('Indices'), dataIndex: 'index_count', align: 'right' },
        { title: t('Documents'), dataIndex: 'docs_count', align: 'right', render: (v: number) => count(v) },
        { title: t('Size'), dataIndex: 'store_bytes', align: 'right', render: (v: number) => bytes(v) },
        { title: t('Indexing'), dataIndex: 'indexing_rate', align: 'right', render: (v: number) => rate(v) },
        {
          title: t('Owned because'),
          key: 'why',
          render: (_, f) => <Typography.Text type="secondary">{f.owner_detail}</Typography.Text>,
        },
      ]}
    />
  )
}

function Credentials({ credentials }: { credentials: Credential[] }) {
  return (
    <Flex vertical gap={8}>
      <Typography.Text type="secondary">{t('Roles, users and API keys of the clusters that belong to this project or may use its index patterns, from their definitions (ES Manager never sees passwords or key values).')}</Typography.Text>
      <Table<Credential>
        rowKey={(c) => `${c.cluster_id}:${c.kind}:${c.name}`}
        size="small"
        dataSource={credentials}
        pagination={{ pageSize: 25, hideOnSinglePage: true }}
        locale={{ emptyText: t('No role, user or API key is linked to this project.') }}
        columns={[
          { title: t('Kind'), dataIndex: 'kind', render: (k: string) => <Tag>{k.replace('_', ' ')}</Tag> },
          { title: t('Name'), dataIndex: 'name', render: (n: string) => <Typography.Text code>{n}</Typography.Text> },
          { title: t('Cluster'), dataIndex: 'cluster' },
          {
            title: t('Access'),
            dataIndex: 'access',
            render: (a: string | null) => (a ? <Tag color={a === 'write' ? 'blue' : undefined}>{a}</Tag> : '–'),
          },
          { title: t('Why it is listed'), dataIndex: 'via', render: (v: string) => <Typography.Text type="secondary">{v}</Typography.Text> },
          {
            title: t('Expires'),
            key: 'expires',
            render: (_, c) =>
              c.kind !== 'api_key' ? (
                '–'
              ) : c.never_expires ? (
                <Tooltip title={t('API keys without expiry stay valid until someone invalidates them')}>
                  <span>
                    <WarningFilled style={{ color: STATUS.warning, marginInlineEnd: 4 }} aria-label={t('warning')} />{t('never')}</span>
                </Tooltip>
              ) : (
                dateTime(c.expires_at)
              ),
          },
        ]}
      />
    </Flex>
  )
}

function People({ project }: { project: ProjectDetail }) {
  const { hasRole } = useAuth()
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const admin = hasRole('admin')
  const users = useQuery({
    queryKey: ['admin-users'],
    enabled: admin,
    queryFn: async (): Promise<AdminUser[]> => unwrap(await api.GET('/api/admin/users')),
  })
  const [pick, setPick] = useState<number | undefined>()
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['project', project.id] })
  const put = useMutation({
    mutationFn: async ({ userId, role }: { userId: number; role: 'owner' | 'member' }) =>
      unwrap(await api.PUT('/api/projects/{project_id}/members/{user_id}', { params: { path: { project_id: project.id, user_id: userId } }, body: { role } })),
    onSuccess: () => { setPick(undefined); refresh() },
    onError: (error) => void message.error(error.message),
  })
  const remove = useMutation({
    mutationFn: async (userId: number) =>
      unwrap(await api.DELETE('/api/projects/{project_id}/members/{user_id}', { params: { path: { project_id: project.id, user_id: userId } } })),
    onSuccess: refresh,
  })
  const current = new Set(project.people.map((m) => m.user_id))
  return (
    <Flex vertical gap={12}>
      <Typography.Text type="secondary">{t('Portal users of this project. Developers see the projects they belong to (their index patterns, fields, history and activity) and nothing else.')}</Typography.Text>
      {admin && (
        <Flex gap={8}>
          <Select<number> showSearch optionFilterProp="label" placeholder={t('Add a user…')} style={{ width: 280 }} value={pick}
            onChange={setPick}
            options={users.data?.filter((u) => !current.has(u.id)).map((u) => ({ value: u.id, label: `${u.username} (${u.roles.join(', ')})` }))} />
          <Button disabled={!pick} loading={put.isPending} onClick={() => pick && put.mutate({ userId: pick, role: 'member' })}>{t('Add')}</Button>
        </Flex>
      )}
      <Table<ProjectMember>
        rowKey="user_id"
        size="small"
        dataSource={project.people}
        pagination={false}
        locale={{ emptyText: t('Nobody yet.') }}
        columns={[
          { title: t('User'), key: 'user', render: (_, m) => <span>{m.display_name || m.username} <Typography.Text type="secondary">{m.username}</Typography.Text></span> },
          { title: t('Portal roles'), dataIndex: 'roles', render: (r: string[]) => r.map((x) => <Tag key={x}>{roleLabel(x)}</Tag>) },
          {
            title: t('Added'),
            dataIndex: 'source',
            render: (s: string) =>
              s === 'directory' ? (
                <Tooltip title={t("From the project's AD groups: kept in step at each sign-in")}>
                  <Tag color="blue">{t('from AD')}</Tag>
                </Tooltip>
              ) : (
                <Tag>{t('by an admin')}</Tag>
              ),
          },
          {
            title: t('In this project'),
            dataIndex: 'role',
            render: (role: string, m) =>
              admin ? (
                <Select size="small" value={role} style={{ width: 110 }}
                  onChange={(value) => put.mutate({ userId: m.user_id, role: value as 'owner' | 'member' })}
                  options={[{ value: 'owner', label: t('owner') }, { value: 'member', label: t('member') }]} />
              ) : (
                role
              ),
          },
          ...(admin
            ? [{
                title: '',
                key: 'remove',
                render: (_: unknown, m: ProjectMember) =>
                  m.source === 'directory' ? (
                    <Tooltip title={t("Comes from the project's AD groups: remove the user from the group in AD")}>
                      <Button size="small" disabled>{t('Remove')}</Button>
                    </Tooltip>
                  ) : (
                    <Popconfirm title={t('Remove {username} from the project?', { username: m.username })} onConfirm={() => remove.mutate(m.user_id)}>
                      <Button size="small" danger>{t('Remove')}</Button>
                    </Popconfirm>
                  ),
              }]
            : []),
        ]}
      />
    </Flex>
  )
}

function Rules({ project }: { project: ProjectDetail }) {
  const { hasRole } = useAuth()
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const admin = hasRole('admin')
  const [form] = Form.useForm<RuleValues>()
  const kind = (Form.useWatch('kind', form) as RuleValues['kind'] | undefined) ?? 'pattern'
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['project', project.id] })
    void queryClient.invalidateQueries({ queryKey: ['unowned'] })
  }
  const add = useMutation({
    mutationFn: async (values: RuleValues) =>
      unwrap(await api.POST('/api/projects/{project_id}/rules', { params: { path: { project_id: project.id } }, body: { ...values, note: values.note || null } })),
    onSuccess: (rule) => {
      void message.success(
        rule.kind === 'system'
          ? t('System {system} owns {count} index pattern(s)', { system: rule.pattern, count: rule.owns })
          : t('Rule {pattern} owns {count} index pattern(s)', { pattern: rule.pattern, count: rule.owns }),
      )
      form.resetFields()
      refresh()
    },
    onError: (error) => void message.error(error.message),
  })
  const remove = useMutation({
    mutationFn: async (ruleId: number) =>
      unwrap(await api.DELETE('/api/projects/{project_id}/rules/{rule_id}', { params: { path: { project_id: project.id, rule_id: ruleId } } })),
    onSuccess: refresh,
  })
  return (
    <Flex vertical gap={12}>
      <Typography.Text type="secondary">{t("Index name patterns this project owns, on every cluster of this portal. A pattern's _meta and an admin's assignment come first; among rules, the higher priority wins, then the more specific pattern.")}</Typography.Text>
      <Typography.Text type="secondary">{t('A system rule gives the project every index whose first word is the system, by the naming rule of the cluster report (orders: orders-events-2026.11.01, orders_api, logs-orders.events-prod).')}</Typography.Text>
      {admin && (
        <Form form={form} layout="inline" initialValues={{ kind: 'pattern', priority: 100 }} onFinish={(values) => add.mutate(values)}>
          <Form.Item name="kind">
            <Segmented
              options={[
                { value: 'pattern', label: t('Index pattern') },
                { value: 'system', label: t('System') },
              ]}
            />
          </Form.Item>
          <Form.Item name="pattern" rules={[{ required: true, message: kind === 'system' ? t('Enter a system') : t('Enter a pattern') }]}>
            <Input placeholder={kind === 'system' ? t('orders') : t('orders-*')} style={{ width: 220 }} />
          </Form.Item>
          <Form.Item name="priority" tooltip={t('Higher wins')}>
            <InputNumber min={0} max={1000} style={{ width: 90 }} />
          </Form.Item>
          <Form.Item name="note">
            <Input placeholder={t('Note (optional)')} style={{ width: 220 }} />
          </Form.Item>
          <Button htmlType="submit" loading={add.isPending}>{t('Add rule')}</Button>
        </Form>
      )}
      <Table<OwnershipRule>
        rowKey="id"
        size="small"
        dataSource={project.rules}
        pagination={false}
        locale={{ emptyText: t('No rules.') }}
        columns={[
          {
            title: t('Pattern'),
            dataIndex: 'pattern',
            render: (p: string, r) => (
              <Flex gap={6} align="center">
                {r.kind === 'system' && <Tag color="blue">{t('system')}</Tag>}
                <Typography.Text code>{p}</Typography.Text>
              </Flex>
            ),
          },
          { title: t('Cluster'), dataIndex: 'cluster', render: (c: string | null) => c ?? t('every cluster') },
          { title: t('Priority'), dataIndex: 'priority', align: 'right' },
          { title: t('Owns now'), dataIndex: 'owns', align: 'right' },
          { title: t('Note'), dataIndex: 'note', render: (n: string | null) => n ?? '' },
          { title: t('Added'), key: 'added', render: (_, r) => (r.created_by ? t('{when} by {user}', { when: ago(r.created_at), user: r.created_by }) : ago(r.created_at)) },
          ...(admin
            ? [{
                title: '',
                key: 'remove',
                render: (_: unknown, r: OwnershipRule) => (
                  <Popconfirm title={t('Delete the rule {pattern}?', { pattern: r.pattern })} onConfirm={() => remove.mutate(r.id)}>
                    <Button size="small" danger>{t('Delete')}</Button>
                  </Popconfirm>
                ),
              }]
            : []),
        ]}
      />
    </Flex>
  )
}

interface RuleValues {
  kind: 'pattern' | 'system'
  pattern: string
  priority: number
  note?: string
}

function Activity({ events }: { events: ChangeEvent[] }) {
  return (
    <Table<ChangeEvent>
      rowKey="id"
      size="small"
      dataSource={events}
      pagination={{ pageSize: 25, hideOnSinglePage: true }}
      locale={{ emptyText: t('No changes to these index patterns yet.') }}
      expandable={{
        rowExpandable: (row) => Object.keys(row.details ?? {}).length > 0,
        expandedRowRender: (row) => <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap' }}>{JSON.stringify(row.details, null, 2)}</pre>,
      }}
      columns={[
        { title: t('When'), dataIndex: 'ts', width: 110, render: (ts: string) => <Tooltip title={dateTime(ts)}>{ago(ts)}</Tooltip> },
        { title: t('Severity'), dataIndex: 'severity', width: 110, render: (s: string) => <SeverityTag severity={s} /> },
        { title: t('Cluster'), dataIndex: 'cluster', width: 140 },
        { title: t('Change'), dataIndex: 'summary' },
      ]}
    />
  )
}

const CONTACT_ROLE_LABELS: Record<string, string> = {
  lead: msg('Team lead'),
  technical: msg('Technical contact'),
  on_call: msg('On call'),
  other: msg('Other'),
}

export function ProjectPage() {
  const { projectId } = useParams()
  const id = Number(projectId)
  const navigate = useNavigate()
  const { hasRole, user } = useAuth()
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [editing, setEditing] = useState(false)
  const detail = useQuery({
    queryKey: ['project', id],
    enabled: Number.isInteger(id),
    queryFn: async (): Promise<ProjectDetail> =>
      unwrap(await api.GET('/api/projects/{project_id}', { params: { path: { project_id: id } } })),
  })
  const findings = useQuery({
    queryKey: ['project-findings', id],
    enabled: Number.isInteger(id),
    queryFn: async () => unwrap(await api.GET('/api/advisor/projects/{project_id}', { params: { path: { project_id: id } } })),
  })
  // A change or retire request, opened from here; both start as a draft to fill in.
  const ask = useMutation({
    mutationFn: async (kind: 'change' | 'retire') =>
      unwrap(await api.POST('/api/projects/{project_id}/requests', { params: { path: { project_id: id } }, body: { kind } })),
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: ['requests'] })
      void navigate(`/requests/${created.id}/edit`)
    },
    onError: (error) => void message.error(error.message),
  })
  const remove = useMutation({
    mutationFn: async () => unwrap(await api.DELETE('/api/projects/{project_id}', { params: { path: { project_id: id } } })),
    onSuccess: () => {
      void message.success(t('Project deleted; its index patterns are unowned again'))
      void queryClient.invalidateQueries({ queryKey: ['projects'] })
      void navigate('/projects')
    },
  })

  if (detail.isError) {
    const status = detail.error instanceof ApiError ? detail.error.status : 0
    return (
      <Result
        status={status === 403 ? '403' : status === 404 ? '404' : 'error'}
        title={status === 403 ? t('Not your project') : status === 404 ? t('Project not found') : t('Could not load this project')}
        subTitle={detail.error.message}
        extra={<Link to="/">{t('Back')}</Link>}
      />
    )
  }
  const p = detail.data
  if (!p) return <Skeleton active />
  const contacts = p.contacts as { role?: string; name?: string; email?: string; phone?: string }[]
  const admin = hasRole('admin')
  const member = admin || p.people.some((m) => m.user_id === user?.id)
  const retired = Boolean(p.retired_at)

  return (
    <Flex vertical gap={16}>
      <Breadcrumb items={[{ title: hasRole('viewer') ? <Link to="/projects">{t('Projects')}</Link> : <Link to="/">{t('My projects')}</Link> }, { title: p.name }]} />
      <Flex justify="space-between" align="start" wrap gap={12}>
        <Flex vertical gap={4} data-tour="project-header">
          <Typography.Title level={2} style={{ margin: 0 }}>{p.name}</Typography.Title>
          <Flex gap={4} wrap align="center">
            <Typography.Text code>{p.slug}</Typography.Text>
            <CriticalityTag value={p.criticality} />
            <ClassificationTag value={p.classification} />
            {retired && <Tag color="default">{t('retired')}</Tag>}
            {p.team && <Typography.Text type="secondary">{t('team {team}', { team: p.team })}</Typography.Text>}
          </Flex>
        </Flex>
        <Flex gap={8} wrap data-tour="project-actions">
          <Button icon={<FileTextOutlined />} onClick={() => void navigate(`/projects/${p.id}/report`)}>
            {t('Report')}
          </Button>
          {member && !retired && (
            <>
              <Button icon={<SwapOutlined />} loading={ask.isPending && ask.variables === 'change'} onClick={() => ask.mutate('change')}>
                {t('Ask for a change')}
              </Button>
              <Popconfirm
                title={t('Retire {name}?', { name: p.name })}
                description={t("A retire request opens: say why, and send it. When the DBA team sets it up, the project's access ends; its data stays.")}
                okText={t('Open a retire request')}
                onConfirm={() => ask.mutate('retire')}
              >
                <Button icon={<StopOutlined />} loading={ask.isPending && ask.variables === 'retire'}>
                  {t('Retire the project…')}
                </Button>
              </Popconfirm>
            </>
          )}
        </Flex>
        {admin && (
          <Flex gap={8}>
            <Button onClick={() => setEditing(true)}>{t('Edit')}</Button>
            <Popconfirm title={t('Delete {name}?', { name: p.name })} description={t('Its rules and memberships are deleted; its index patterns become unowned.')}
              onConfirm={() => remove.mutate()}>
              <Button danger loading={remove.isPending}>{t('Delete')}</Button>
            </Popconfirm>
          </Flex>
        )}
      </Flex>
      {retired && (
        <Alert
          type="info"
          showIcon
          title={t('Retired on {date}: its access is off, and its data stays until the DBA team deletes it.', { date: dateTime(p.retired_at) })}
          action={<Link to={`/projects/${p.id}/report`}>{t('What it has')}</Link>}
        />
      )}
      {p.patterns === 0 && <Alert type="info" showIcon title={t('This project owns no index pattern yet')} description={t('Add an ownership rule (Rules tab), or assign index patterns from Projects → Unowned index patterns.')} />}
      {findings.data && findings.data.length > 0 && (
        <Card size="small" title={t("Advisor: {length} finding(s) about this project's data", { length: findings.data.length })}>
          <FindingList findings={findings.data} />
        </Card>
      )}
      <Row gutter={[12, 12]}>
        <Col xs={12} lg={4}><Tile label={t('Index patterns')} value={count(p.patterns)} /></Col>
        <Col xs={12} lg={4}><Tile label={t('Indices')} value={count(p.indices)} /></Col>
        <Col xs={12} lg={4}><Tile label={t('Documents')} value={count(p.docs)} /></Col>
        <Col xs={12} lg={4}><Tile label={t('Size on disk')} value={bytes(p.store_bytes)} /></Col>
        <Col xs={12} lg={4}><Tile label={t('Indexing')} value={rate(p.indexing_rate)} /></Col>
        <Col xs={12} lg={4}><Tile label={t('Search')} value={rate(p.search_rate)} /></Col>
      </Row>
      <Descriptions
        size="small"
        bordered
        column={{ xs: 1, md: 2 }}
        items={[
          { key: 'desc', label: t('What it is for'), span: 2, children: p.description ?? '–' },
          {
            key: 'contacts',
            label: t('Contacts'),
            span: 2,
            children: contacts.length ? (
              <Flex vertical gap={2}>
                {contacts.map((c, i) => (
                  <span key={i}>
                    <Tag>{c.role ? t(CONTACT_ROLE_LABELS[c.role] ?? c.role.replace('_', ' ')) : t('contact')}</Tag>
                    {c.name}
                    {c.email && <> · <Typography.Link href={`mailto:${c.email}`}>{c.email}</Typography.Link></>}
                    {c.phone && ` · ${c.phone}`}
                  </span>
                ))}
              </Flex>
            ) : (
              '–'
            ),
          },
          { key: 'aliases', label: t('Other names'), children: p.aliases.length ? p.aliases.join(', ') : '–' },
          { key: 'groups', label: t('AD groups'), children: p.directory_groups.length ? p.directory_groups.map((g) => <Tag key={g}>{g}</Tag>) : '–' },
          { key: 'members', label: t('Members'), children: p.members },
        ]}
      />
      <div data-tour="project-tabs">
      <Tabs
        activeKey={params.get('tab') ?? 'patterns'}
        onChange={(key) => setParams({ tab: key }, { replace: true })}
        items={[
          { key: 'patterns', label: t('Index patterns ({length})', { length: p.families.length }), children: <Patterns families={p.families} /> },
          { key: 'growth', label: t('Growth'), children: <Growth projectId={p.id} /> },
          { key: 'credentials', label: t('Credentials ({length})', { length: p.credentials.length }), children: <Credentials credentials={p.credentials} /> },
          { key: 'people', label: t('People ({length})', { length: p.people.length }), children: <People project={p} /> },
          { key: 'rules', label: t('Rules ({length})', { length: p.rules.length }), children: <Rules project={p} /> },
          { key: 'activity', label: t('Activity'), children: <Activity events={p.events} /> },
        ]}
      />
      </div>
      <ProjectForm open={editing} project={p} onClose={() => setEditing(false)} />
    </Flex>
  )
}

