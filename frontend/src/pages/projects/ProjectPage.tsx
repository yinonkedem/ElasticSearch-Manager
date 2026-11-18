import { WarningFilled } from '@ant-design/icons'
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
      <ChartCard title="Size on disk (all index patterns)" area data={metrics.data} fetching={metrics.isFetching} format={bytes}
        lines={[{ field: 'store.bytes', name: 'Size' }]} />
      <ChartCard title="Documents" data={metrics.data} fetching={metrics.isFetching} format={count}
        lines={[{ field: 'docs.count', name: 'Documents' }]} />
      <ChartCard title="Indexing rate (documents/s)" data={metrics.data} fetching={metrics.isFetching} format={rate}
        lines={[{ field: 'indexing.rate', name: 'Indexing' }]} />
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
      locale={{ emptyText: 'This project owns no index pattern yet: add a rule, or assign patterns from Projects → Unowned.' }}
      columns={[
        {
          title: 'Index pattern',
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
          title: 'Cluster',
          key: 'cluster',
          render: (_, f) =>
            hasRole('viewer') ? <Link to={`/clusters/${f.cluster_id}`}>{f.cluster}</Link> : f.cluster,
        },
        { title: 'Indices', dataIndex: 'index_count', align: 'right' },
        { title: 'Documents', dataIndex: 'docs_count', align: 'right', render: (v: number) => count(v) },
        { title: 'Size', dataIndex: 'store_bytes', align: 'right', render: (v: number) => bytes(v) },
        { title: 'Indexing', dataIndex: 'indexing_rate', align: 'right', render: (v: number) => rate(v) },
        {
          title: 'Owned because',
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
      <Typography.Text type="secondary">
        Roles, users and API keys of the clusters that belong to this project or may use its index patterns, from their
        definitions (ES Manager never sees passwords or key values).
      </Typography.Text>
      <Table<Credential>
        rowKey={(c) => `${c.cluster_id}:${c.kind}:${c.name}`}
        size="small"
        dataSource={credentials}
        pagination={{ pageSize: 25, hideOnSinglePage: true }}
        locale={{ emptyText: 'No role, user or API key is linked to this project.' }}
        columns={[
          { title: 'Kind', dataIndex: 'kind', render: (k: string) => <Tag>{k.replace('_', ' ')}</Tag> },
          { title: 'Name', dataIndex: 'name', render: (n: string) => <Typography.Text code>{n}</Typography.Text> },
          { title: 'Cluster', dataIndex: 'cluster' },
          {
            title: 'Access',
            dataIndex: 'access',
            render: (a: string | null) => (a ? <Tag color={a === 'write' ? 'blue' : undefined}>{a}</Tag> : '–'),
          },
          { title: 'Why it is listed', dataIndex: 'via', render: (v: string) => <Typography.Text type="secondary">{v}</Typography.Text> },
          {
            title: 'Expires',
            key: 'expires',
            render: (_, c) =>
              c.kind !== 'api_key' ? (
                '–'
              ) : c.never_expires ? (
                <Tooltip title="API keys without expiry stay valid until someone invalidates them">
                  <span>
                    <WarningFilled style={{ color: STATUS.warning, marginRight: 4 }} aria-label="warning" />
                    never
                  </span>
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
      <Typography.Text type="secondary">
        Portal users of this project. Developers see the projects they belong to (their index patterns, fields,
        history and activity) and nothing else.
      </Typography.Text>
      {admin && (
        <Flex gap={8}>
          <Select<number> showSearch optionFilterProp="label" placeholder="Add a user…" style={{ width: 280 }} value={pick}
            onChange={setPick}
            options={users.data?.filter((u) => !current.has(u.id)).map((u) => ({ value: u.id, label: `${u.username} (${u.roles.join(', ')})` }))} />
          <Button disabled={!pick} loading={put.isPending} onClick={() => pick && put.mutate({ userId: pick, role: 'member' })}>
            Add
          </Button>
        </Flex>
      )}
      <Table<ProjectMember>
        rowKey="user_id"
        size="small"
        dataSource={project.people}
        pagination={false}
        locale={{ emptyText: 'Nobody yet.' }}
        columns={[
          { title: 'User', key: 'user', render: (_, m) => <span>{m.display_name || m.username} <Typography.Text type="secondary">{m.username}</Typography.Text></span> },
          { title: 'Portal roles', dataIndex: 'roles', render: (r: string[]) => r.map((x) => <Tag key={x}>{x}</Tag>) },
          {
            title: 'Added',
            dataIndex: 'source',
            render: (s: string) =>
              s === 'directory' ? (
                <Tooltip title="From the project's AD groups: kept in step at each sign-in">
                  <Tag color="blue">from AD</Tag>
                </Tooltip>
              ) : (
                <Tag>by an admin</Tag>
              ),
          },
          {
            title: 'In this project',
            dataIndex: 'role',
            render: (role: string, m) =>
              admin ? (
                <Select size="small" value={role} style={{ width: 110 }}
                  onChange={(value) => put.mutate({ userId: m.user_id, role: value as 'owner' | 'member' })}
                  options={[{ value: 'owner', label: 'owner' }, { value: 'member', label: 'member' }]} />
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
                    <Tooltip title="Comes from the project's AD groups: remove the user from the group in AD">
                      <Button size="small" disabled>Remove</Button>
                    </Tooltip>
                  ) : (
                    <Popconfirm title={`Remove ${m.username} from the project?`} onConfirm={() => remove.mutate(m.user_id)}>
                      <Button size="small" danger>Remove</Button>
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
  const [form] = Form.useForm<{ pattern: string; priority: number; note?: string }>()
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['project', project.id] })
    void queryClient.invalidateQueries({ queryKey: ['unowned'] })
  }
  const add = useMutation({
    mutationFn: async (values: { pattern: string; priority: number; note?: string }) =>
      unwrap(await api.POST('/api/projects/{project_id}/rules', { params: { path: { project_id: project.id } }, body: { ...values, note: values.note || null } })),
    onSuccess: (rule) => {
      void message.success(`Rule ${rule.pattern} owns ${rule.owns} index pattern(s)`)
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
      <Typography.Text type="secondary">
        Index name patterns this project owns, on every cluster of this portal. A pattern's _meta and an admin's
        assignment come first; among rules, the higher priority wins, then the more specific pattern.
      </Typography.Text>
      {admin && (
        <Form form={form} layout="inline" initialValues={{ priority: 100 }} onFinish={(values) => add.mutate(values)}>
          <Form.Item name="pattern" rules={[{ required: true, message: 'Enter a pattern' }]}>
            <Input placeholder="orders-*" style={{ width: 220 }} />
          </Form.Item>
          <Form.Item name="priority" tooltip="Higher wins">
            <InputNumber min={0} max={1000} style={{ width: 90 }} />
          </Form.Item>
          <Form.Item name="note">
            <Input placeholder="Note (optional)" style={{ width: 220 }} />
          </Form.Item>
          <Button htmlType="submit" loading={add.isPending}>Add rule</Button>
        </Form>
      )}
      <Table<OwnershipRule>
        rowKey="id"
        size="small"
        dataSource={project.rules}
        pagination={false}
        locale={{ emptyText: 'No rules.' }}
        columns={[
          { title: 'Pattern', dataIndex: 'pattern', render: (p: string) => <Typography.Text code>{p}</Typography.Text> },
          { title: 'Cluster', dataIndex: 'cluster', render: (c: string | null) => c ?? 'every cluster' },
          { title: 'Priority', dataIndex: 'priority', align: 'right' },
          { title: 'Owns now', dataIndex: 'owns', align: 'right' },
          { title: 'Note', dataIndex: 'note', render: (n: string | null) => n ?? '' },
          { title: 'Added', key: 'added', render: (_, r) => `${ago(r.created_at)}${r.created_by ? ` by ${r.created_by}` : ''}` },
          ...(admin
            ? [{
                title: '',
                key: 'remove',
                render: (_: unknown, r: OwnershipRule) => (
                  <Popconfirm title={`Delete the rule ${r.pattern}?`} onConfirm={() => remove.mutate(r.id)}>
                    <Button size="small" danger>Delete</Button>
                  </Popconfirm>
                ),
              }]
            : []),
        ]}
      />
    </Flex>
  )
}

function Activity({ events }: { events: ChangeEvent[] }) {
  return (
    <Table<ChangeEvent>
      rowKey="id"
      size="small"
      dataSource={events}
      pagination={{ pageSize: 25, hideOnSinglePage: true }}
      locale={{ emptyText: 'No changes to these index patterns yet.' }}
      expandable={{
        rowExpandable: (row) => Object.keys(row.details ?? {}).length > 0,
        expandedRowRender: (row) => <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap' }}>{JSON.stringify(row.details, null, 2)}</pre>,
      }}
      columns={[
        { title: 'When', dataIndex: 'ts', width: 110, render: (ts: string) => <Tooltip title={dateTime(ts)}>{ago(ts)}</Tooltip> },
        { title: 'Severity', dataIndex: 'severity', width: 110, render: (s: string) => <SeverityTag severity={s} /> },
        { title: 'Cluster', dataIndex: 'cluster', width: 140 },
        { title: 'Change', dataIndex: 'summary' },
      ]}
    />
  )
}

export function ProjectPage() {
  const { projectId } = useParams()
  const id = Number(projectId)
  const navigate = useNavigate()
  const { hasRole } = useAuth()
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
  const remove = useMutation({
    mutationFn: async () => unwrap(await api.DELETE('/api/projects/{project_id}', { params: { path: { project_id: id } } })),
    onSuccess: () => {
      void message.success('Project deleted; its index patterns are unowned again')
      void queryClient.invalidateQueries({ queryKey: ['projects'] })
      void navigate('/projects')
    },
  })

  if (detail.isError) {
    const status = detail.error instanceof ApiError ? detail.error.status : 0
    return (
      <Result
        status={status === 403 ? '403' : status === 404 ? '404' : 'error'}
        title={status === 403 ? 'Not your project' : status === 404 ? 'Project not found' : 'Could not load this project'}
        subTitle={detail.error.message}
        extra={<Link to="/">Back</Link>}
      />
    )
  }
  const p = detail.data
  if (!p) return <Skeleton active />
  const contacts = p.contacts as { role?: string; name?: string; email?: string; phone?: string }[]
  const admin = hasRole('admin')

  return (
    <Flex vertical gap={16}>
      <Breadcrumb items={[{ title: hasRole('viewer') ? <Link to="/projects">Projects</Link> : <Link to="/">My projects</Link> }, { title: p.name }]} />
      <Flex justify="space-between" align="start" wrap gap={12}>
        <Flex vertical gap={4}>
          <Typography.Title level={2} style={{ margin: 0 }}>{p.name}</Typography.Title>
          <Flex gap={4} wrap align="center">
            <Typography.Text code>{p.slug}</Typography.Text>
            <CriticalityTag value={p.criticality} />
            <ClassificationTag value={p.classification} />
            {p.team && <Typography.Text type="secondary">team {p.team}</Typography.Text>}
          </Flex>
        </Flex>
        {admin && (
          <Flex gap={8}>
            <Button onClick={() => setEditing(true)}>Edit</Button>
            <Popconfirm title={`Delete ${p.name}?`} description="Its rules and memberships are deleted; its index patterns become unowned."
              onConfirm={() => remove.mutate()}>
              <Button danger loading={remove.isPending}>Delete</Button>
            </Popconfirm>
          </Flex>
        )}
      </Flex>
      {p.patterns === 0 && <Alert type="info" showIcon title="This project owns no index pattern yet" description="Add an ownership rule (Rules tab), or assign index patterns from Projects → Unowned index patterns." />}
      {findings.data && findings.data.length > 0 && (
        <Card size="small" title={`Advisor: ${findings.data.length} finding(s) about this project's data`}>
          <FindingList findings={findings.data} />
        </Card>
      )}
      <Row gutter={[12, 12]}>
        <Col xs={12} lg={4}><Tile label="Index patterns" value={count(p.patterns)} /></Col>
        <Col xs={12} lg={4}><Tile label="Indices" value={count(p.indices)} /></Col>
        <Col xs={12} lg={4}><Tile label="Documents" value={count(p.docs)} /></Col>
        <Col xs={12} lg={4}><Tile label="Size on disk" value={bytes(p.store_bytes)} /></Col>
        <Col xs={12} lg={4}><Tile label="Indexing" value={rate(p.indexing_rate)} /></Col>
        <Col xs={12} lg={4}><Tile label="Search" value={rate(p.search_rate)} /></Col>
      </Row>
      <Descriptions
        size="small"
        bordered
        column={{ xs: 1, md: 2 }}
        items={[
          { key: 'desc', label: 'What it is for', span: 2, children: p.description ?? '–' },
          {
            key: 'contacts',
            label: 'Contacts',
            span: 2,
            children: contacts.length ? (
              <Flex vertical gap={2}>
                {contacts.map((c, i) => (
                  <span key={i}>
                    <Tag>{(c.role ?? 'contact').replace('_', ' ')}</Tag>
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
          { key: 'aliases', label: 'Other names', children: p.aliases.length ? p.aliases.join(', ') : '–' },
          { key: 'groups', label: 'AD groups', children: p.directory_groups.length ? p.directory_groups.map((g) => <Tag key={g}>{g}</Tag>) : '–' },
          { key: 'members', label: 'Members', children: p.members },
        ]}
      />
      <Tabs
        activeKey={params.get('tab') ?? 'patterns'}
        onChange={(key) => setParams({ tab: key }, { replace: true })}
        items={[
          { key: 'patterns', label: `Index patterns (${p.families.length})`, children: <Patterns families={p.families} /> },
          { key: 'growth', label: 'Growth', children: <Growth projectId={p.id} /> },
          { key: 'credentials', label: `Credentials (${p.credentials.length})`, children: <Credentials credentials={p.credentials} /> },
          { key: 'people', label: `People (${p.people.length})`, children: <People project={p} /> },
          { key: 'rules', label: `Rules (${p.rules.length})`, children: <Rules project={p} /> },
          { key: 'activity', label: 'Activity', children: <Activity events={p.events} /> },
        ]}
      />
      <ProjectForm open={editing} project={p} onClose={() => setEditing(false)} />
    </Flex>
  )
}

