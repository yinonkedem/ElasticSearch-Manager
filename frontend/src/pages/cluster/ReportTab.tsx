import { DownloadOutlined, LinkOutlined, ReloadOutlined, SettingOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  App,
  Button,
  Card,
  Checkbox,
  Drawer,
  Empty,
  Flex,
  Form,
  Input,
  Modal,
  Radio,
  Segmented,
  Select,
  Skeleton,
  Switch,
  Table,
  Tag,
  Tooltip,
  Typography,
} from 'antd'
import { type ReactNode, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router'

import {
  api,
  type ClusterReport,
  type ClusterScan,
  type Project,
  type ReportMember,
  type ReportNaming,
  type ReportPatternRow,
  type ReportPeriod,
  type SystemLink,
  unwrap,
} from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { type BarSeries, PeriodBarChart } from '../../components/PeriodBarChart'
import { HealthTag } from '../../components/StatusTags'
import { TimeSeriesChart } from '../../components/TimeSeriesChart'
import { language, msg, t } from '../../i18n'
import { INK, SERIES } from '../../theme/viz'
import { ago, bytes, count, date } from '../../utils/format'
import { watermarkText } from './watermark'

/** The kinds of index pattern, as the report names them. */
const TYPES: Record<string, string> = {
  daily: msg('daily'),
  weekly: msg('weekly'),
  monthly: msg('monthly'),
  yearly: msg('yearly'),
  rollover: msg('rollover'),
  'no date': msg('no date'),
  mixed: msg('mixed'),
  'data stream': msg('data stream'),
}
const HEALTH_RANK: Record<string, number> = { green: 0, yellow: 1, red: 2, unknown: 3 }
const OPEN = new Set(['requested', 'running'])
type Owner = ReportPatternRow['owners'][number]

/** A row of the patterns table: an index pattern, or a system with its patterns. */
interface Row {
  key: string
  name: string
  system: string
  subsystem: string
  granularity: string
  owners: Owner[]
  unowned: number
  index_count: number
  pri_shards: number
  rep_shards: number
  total_shards: number
  docs: number
  store_bytes: number
  pri_store_bytes: number
  avg_index_bytes: number
  avg_pri_shard_bytes: number
  pct: number
  health: string
  first: string
  last: string
  group?: ReportPatternRow
  children?: Row[]
}

function patternRow(g: ReportPatternRow): Row {
  return {
    key: `p:${g.pattern}`,
    name: g.pattern,
    system: g.system,
    subsystem: g.subsystem,
    granularity: g.granularity,
    owners: g.owners,
    unowned: g.unowned,
    index_count: g.index_count,
    pri_shards: g.pri_shards,
    rep_shards: g.rep_shards,
    total_shards: g.total_shards,
    docs: g.docs,
    store_bytes: g.store_bytes,
    pri_store_bytes: g.pri_store_bytes,
    avg_index_bytes: g.avg_index_bytes,
    avg_pri_shard_bytes: g.avg_pri_shard_bytes,
    pct: g.pct,
    health: g.health,
    first: g.first,
    last: g.last,
    group: g,
  }
}

function systemRow(system: string, rows: Row[]): Row {
  const sum = (key: keyof Row) => rows.reduce((total, r) => total + (r[key] as number), 0)
  const owners = new Map<number, Owner>()
  rows.forEach((r) => r.owners.forEach((o) => owners.set(o.id, o)))
  const index_count = sum('index_count')
  const pri_shards = sum('pri_shards')
  const store_bytes = sum('store_bytes')
  const pri_store_bytes = sum('pri_store_bytes')
  return {
    key: `s:${system}`,
    name: system,
    system,
    subsystem: '',
    granularity: '',
    owners: [...owners.values()].sort((a, b) => a.name.localeCompare(b.name)),
    unowned: sum('unowned'),
    index_count,
    pri_shards,
    rep_shards: sum('rep_shards'),
    total_shards: sum('total_shards'),
    docs: sum('docs'),
    store_bytes,
    pri_store_bytes,
    avg_index_bytes: index_count ? store_bytes / index_count : 0,
    avg_pri_shard_bytes: pri_shards ? pri_store_bytes / pri_shards : 0,
    pct: sum('pct'),
    health: rows.reduce((worst, r) => ((HEALTH_RANK[r.health] ?? 3) > (HEALTH_RANK[worst] ?? 3) ? r.health : worst), 'green'),
    first: '',
    last: '',
    children: rows,
  }
}

function periodLabel(period: string): string {
  if (period.length !== 7) return period
  const year = Number(period.slice(0, 4))
  const month = Number(period.slice(5, 7))
  try {
    return new Intl.DateTimeFormat(language(), { month: 'short', year: 'numeric', timeZone: 'UTC' }).format(
      new Date(Date.UTC(year, month - 1, 15)),
    )
  } catch {
    return period
  }
}

function change(current: number, previous: number | undefined) {
  if (!previous) return null
  const value = (100 * (current - previous)) / previous
  return (
    <Typography.Text type={value > 0 ? 'danger' : value < 0 ? 'success' : 'secondary'} style={{ fontSize: 12 }}>
      {value > 0 ? '+' : ''}
      {value.toFixed(1)}%
    </Typography.Text>
  )
}

function Stat({ label, value, sub }: { label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <Card size="small" style={{ minWidth: 150 }}>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        {label}
      </Typography.Text>
      <div style={{ fontSize: 18, fontWeight: 600 }}>{value}</div>
      {sub && (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {sub}
        </Typography.Text>
      )}
    </Card>
  )
}

function Owners({ owners }: { owners: Owner[] }) {
  if (!owners.length) return <Typography.Text type="secondary">–</Typography.Text>
  return (
    <Flex gap={4} wrap>
      {owners.map((o) => (
        <Link key={o.id} to={`/projects/${o.id}`} onClick={(e) => e.stopPropagation()}>
          {o.name}
        </Link>
      ))}
    </Flex>
  )
}

function download(filename: string, content: string) {
  const url = URL.createObjectURL(new Blob([content], { type: 'text/csv' }))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  link.click()
  URL.revokeObjectURL(url)
}

function csv(rows: ReportPatternRow[]): string {
  const keys = ['system', 'subsystem', 'pattern', 'projects', 'granularity', 'health', 'index_count', 'pri_shards',
    'rep_shards', 'total_shards', 'docs', 'store_bytes', 'pri_store_bytes', 'avg_index_bytes', 'avg_pri_shard_bytes',
    'pct', 'first', 'last'] as const
  const cell = (value: unknown) => {
    const text = String(value ?? '').replace(/[⁦-⁩‎‏]/g, '')
    return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
  }
  const line = (g: ReportPatternRow) =>
    keys.map((k) => cell(k === 'projects' ? g.owners.map((o) => o.name).join('; ') : g[k])).join(',')
  return [keys.join(','), ...rows.map(line)].join('\n') + '\n'
}

// ------------------------------------------------------------------ Scan now
function ScanControl({ clusterId }: { clusterId: number }) {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const latest = useQuery({
    queryKey: ['cluster-scan', clusterId],
    queryFn: async (): Promise<ClusterScan | null> =>
      unwrap(await api.GET('/api/clusters/{cluster_id}/scans/latest', { params: { path: { cluster_id: clusterId } } })),
    refetchInterval: (query) => (query.state.data && OPEN.has(query.state.data.status) ? 2000 : false),
  })
  const scan = latest.data ?? null
  const open = Boolean(scan && OPEN.has(scan.status))
  const previous = useRef<string | null>(null)
  useEffect(() => {
    const status = scan?.status ?? null
    if (previous.current && OPEN.has(previous.current) && status && !OPEN.has(status)) {
      // Fresh data: the report and the rest of the cluster's page.
      void queryClient.invalidateQueries({ predicate: (q) => q.queryKey[1] === clusterId })
      if (status === 'done' && !scan?.error) void message.success(t('Scan finished: the report shows the cluster as it is now.'))
    }
    previous.current = status
  }, [scan?.status, scan?.error, clusterId, queryClient, message])
  const start = useMutation({
    mutationFn: async () =>
      unwrap(await api.POST('/api/clusters/{cluster_id}/scans', { params: { path: { cluster_id: clusterId } } })),
    onSuccess: (started) => {
      previous.current = started.status
      queryClient.setQueryData(['cluster-scan', clusterId], started)
    },
    onError: (error) => void message.error(error.message),
  })
  return (
    <Flex vertical gap={4} align="end">
      <Tooltip title={t('Collects the cluster now (health, nodes, indices, mappings, templates, security), instead of waiting for the next collection.')}>
        <Button type="primary" icon={<ReloadOutlined />} loading={open || start.isPending} onClick={() => start.mutate()} data-tour="report-scan">
          {open ? t('Scanning…') : t('Scan now')}
        </Button>
      </Tooltip>
      {scan && !open && (
        <Typography.Text type={scan.status === 'failed' || scan.error ? 'warning' : 'secondary'} style={{ fontSize: 12 }}>
          {scan.status === 'failed'
            ? t('The last scan failed: {error}', { error: scan.error ?? '' })
            : scan.error
              ? t('Last scan {when}: {error}', { when: ago(scan.finished_at), error: scan.error })
              : t('Last scan {when} by {user}', { when: ago(scan.finished_at), user: scan.requested_by ?? '–' })}
        </Typography.Text>
      )}
    </Flex>
  )
}

// ------------------------------------------------------------------ naming rule (admins)
function NamingModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [form] = Form.useForm<ReportNaming>()
  const naming = useQuery({
    queryKey: ['report-naming'],
    enabled: open,
    queryFn: async (): Promise<ReportNaming> => unwrap(await api.GET('/api/report-naming')),
  })
  useEffect(() => {
    if (open && naming.data) form.setFieldsValue(naming.data)
  }, [open, naming.data, form])
  const save = useMutation({
    mutationFn: async (values: ReportNaming) => unwrap(await api.PUT('/api/report-naming', { body: values })),
    onSuccess: (saved) => {
      queryClient.setQueryData(['report-naming'], saved)
      void queryClient.invalidateQueries({ queryKey: ['cluster-report'] })
      void message.success(t('Saved: every cluster report groups indices this way.'))
      onClose()
    },
  })
  return (
    <Modal
      open={open}
      title={t('The naming rule')}
      okText={t('Save')}
      confirmLoading={save.isPending}
      onOk={() => void form.validateFields().then((values) => save.mutate(values))}
      onCancel={onClose}
      destroyOnHidden
    >
      <Typography.Paragraph type="secondary">
        {t('The system of an index is the first word of its name, the subsystem the second: aaa_xxx_2024.01.01 and aaa_xxx-eu are system aaa, pattern aaa_xxx*. System rules of projects use the same rule.')}
      </Typography.Paragraph>
      {save.isError && <Alert type="error" showIcon title={save.error.message} style={{ marginBottom: 12 }} />}
      <Form form={form} layout="vertical" initialValues={{ separators: '-_', patterns: [], include_system: false }}>
        <Form.Item label={t('Characters between the words')} name="separators" rules={[{ required: true, message: t('Required') }]}>
          <Input maxLength={5} style={{ width: 120 }} />
        </Form.Item>
        <Form.Item
          label={t('Patterns of your own')}
          name="patterns"
          extra={t('Indices that match one of these are one pattern, whatever their names say (first match wins), e.g. aaa_legacy*.')}
        >
          <Select mode="tags" tokenSeparators={[',', ' ']} placeholder="aaa_legacy*" open={false} suffixIcon={null} />
        </Form.Item>
        <Form.Item label={t('Internal indices (names starting with a dot) too')} name="include_system" valuePropName="checked">
          <Switch />
        </Form.Item>
      </Form>
    </Modal>
  )
}

// ------------------------------------------------------------------ a system to a project (admins)
function LinkModal({ system, link, onClose }: { system: string | null; link: SystemLink | undefined; onClose: () => void }) {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [mode, setMode] = useState<'existing' | 'new'>('existing')
  const [projectId, setProjectId] = useState<number | null>(null)
  useEffect(() => {
    setMode(link?.suggest_project_id ? 'existing' : 'new')
    setProjectId(link?.suggest_project_id ?? null)
  }, [system, link])
  const projects = useQuery({
    queryKey: ['projects'],
    enabled: system !== null,
    queryFn: async (): Promise<Project[]> => unwrap(await api.GET('/api/projects')),
  })
  const give = useMutation({
    mutationFn: async () => {
      if (!system) return null
      let target = projectId
      if (mode === 'new') {
        const created = unwrap(await api.POST('/api/projects', { body: { slug: system.toLowerCase(), name: system } }))
        target = created.id
      }
      if (!target) throw new Error(t('Choose a project'))
      return unwrap(
        await api.POST('/api/projects/{project_id}/rules', {
          params: { path: { project_id: target } },
          body: { kind: 'system', pattern: system, priority: 100, note: t('Linked from the cluster report') },
        }),
      )
    },
    onSuccess: (rule) => {
      if (rule) void message.success(t('System {system} owns {count} index pattern(s)', { system: rule.pattern, count: rule.owns }))
      void queryClient.invalidateQueries({ queryKey: ['cluster-report'] })
      void queryClient.invalidateQueries({ queryKey: ['projects'] })
      onClose()
    },
  })
  return (
    <Modal
      open={system !== null}
      title={t('Give system {system} to a project', { system: system ?? '' })}
      okText={t('Give it')}
      confirmLoading={give.isPending}
      onOk={() => give.mutate()}
      onCancel={onClose}
      destroyOnHidden
    >
      <Typography.Paragraph type="secondary">
        {t('A system rule gives the project every index whose first word is {system}, on every cluster of this portal, now and later. Patterns an admin assigned, or whose _meta names a project, keep their owner.', { system: system ?? '' })}
      </Typography.Paragraph>
      {give.isError && <Alert type="error" showIcon title={give.error.message} style={{ marginBottom: 12 }} />}
      <Radio.Group value={mode} onChange={(e) => setMode(e.target.value as 'existing' | 'new')}>
        <Flex vertical gap={12}>
          <Radio value="existing">
            <Flex gap={8} align="center" wrap>
              {t('A project')}
              <Select
                showSearch
                optionFilterProp="label"
                style={{ minWidth: 260 }}
                disabled={mode !== 'existing'}
                loading={projects.isPending}
                value={projectId ?? undefined}
                onChange={(value: number) => setProjectId(value)}
                placeholder={t('Choose a project')}
                options={(projects.data ?? [])
                  .filter((p) => !p.retired_at)
                  .map((p) => ({ value: p.id, label: `${p.name} (${p.slug})` }))}
              />
            </Flex>
          </Radio>
          <Radio value="new">{t('A new project named {system}', { system: system ?? '' })}</Radio>
        </Flex>
      </Radio.Group>
    </Modal>
  )
}

// ------------------------------------------------------------------ the patterns
function MembersDrawer({ group, onClose }: { group: ReportPatternRow | null; onClose: () => void }) {
  return (
    <Drawer open={group !== null} onClose={onClose} size="large" title={group?.pattern} destroyOnHidden>
      {group && (
        <Flex vertical gap={12}>
          <Flex gap={8} wrap align="center">
            <Tag>{t(TYPES[group.granularity] ?? group.granularity)}</Tag>
            <Typography.Text type="secondary">{t('System {system}', { system: group.system })}</Typography.Text>
            {group.subsystem !== '-' && <Typography.Text type="secondary">{t('Subsystem {subsystem}', { subsystem: group.subsystem })}</Typography.Text>}
            <Owners owners={group.owners} />
          </Flex>
          <Table<ReportMember>
            rowKey="index"
            size="small"
            dataSource={group.members}
            pagination={{ pageSize: 50, hideOnSinglePage: true, showSizeChanger: false }}
            scroll={{ x: 900 }}
            columns={[
              { title: t('Index'), dataIndex: 'index', render: (v: string) => <Typography.Text>{v}</Typography.Text> },
              { title: t('Health'), dataIndex: 'health', render: (v: string, m) => (m.status === 'close' ? <Tag>{t('closed')}</Tag> : <HealthTag health={v} />) },
              { title: t('Shards'), key: 'shards', render: (_, m) => `${m.pri} × ${1 + m.rep}` },
              { title: t('Documents'), dataIndex: 'docs', align: 'right', sorter: (a, b) => a.docs - b.docs, render: (v: number) => count(v) },
              { title: t('Size'), dataIndex: 'store_bytes', align: 'right', sorter: (a, b) => a.store_bytes - b.store_bytes, render: (v: number) => bytes(v) },
              { title: t('Primary size'), dataIndex: 'pri_store_bytes', align: 'right', render: (v: number) => bytes(v) },
              { title: t('Created (UTC)'), dataIndex: 'created' },
              { title: t('Month of data'), dataIndex: 'month', render: (v: string | null) => (v ? periodLabel(v) : '–') },
            ]}
          />
        </Flex>
      )}
    </Drawer>
  )
}

function PatternsTable({
  report,
  admin,
  onLink,
  q,
  setQ,
}: {
  report: ClusterReport
  admin: boolean
  onLink: (system: string) => void
  q: string
  setQ: (q: string) => void
}) {
  const multi = report.systems.some((s) => s.pattern_count > 1)
  const [deep, setDeep] = useState(false)
  const [type, setType] = useState<string | undefined>()
  const [health, setHealth] = useState<string | undefined>()
  const [bySystem, setBySystem] = useState(multi)
  const [open, setOpen] = useState<ReportPatternRow | null>(null)
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set()) // systems are open, as in the script
  const links = useMemo(() => new Map(report.links.map((l) => [l.system, l])), [report.links])

  const visible = useMemo(() => {
    const query = q.trim().toLowerCase()
    return report.groups.filter((g) => {
      if (type && g.granularity !== type) return false
      if (health && g.health !== health) return false
      if (!query) return true
      if (g.pattern.toLowerCase().includes(query) || g.system.toLowerCase().includes(query)) return true
      if (g.owners.some((o) => o.name.toLowerCase().includes(query) || o.slug.includes(query))) return true
      return deep && g.members.some((m) => m.index.toLowerCase().includes(query))
    })
  }, [report.groups, q, deep, type, health])

  const rows = useMemo(() => {
    if (!bySystem) return visible.map(patternRow)
    const systems = new Map<string, Row[]>()
    visible.forEach((g) => systems.set(g.system, [...(systems.get(g.system) ?? []), patternRow(g)]))
    return [...systems.entries()].flatMap(([system, list]) => (list.length > 1 ? [systemRow(system, list)] : list))
  }, [visible, bySystem])

  const types = [...new Set(report.groups.map((g) => g.granularity))].sort()
  const topLevel = useMemo(() => new Set(rows.map((r) => r.key)), [rows])
  const linkCell = (row: Row) => {
    const link = links.get(row.system)
    const first = !row.children && bySystem && topLevel.has(row.key) // a system with one pattern
    if (!(row.children || first || !bySystem)) return null
    if (link?.rule_project) return <Tag color="blue">{t('system rule')}</Tag>
    if (!admin || row.unowned === 0) return null
    return (
      <Tooltip title={link?.suggest_project ? t('Give it to {project}?', { project: link.suggest_project }) : t('Give the system to a project')}>
        <Button
          size="small"
          type={link?.suggest_project ? 'primary' : 'default'}
          ghost={Boolean(link?.suggest_project)}
          icon={<LinkOutlined />}
          onClick={(e) => {
            e.stopPropagation()
            onLink(row.system)
          }}
        >
          {t('Link…')}
        </Button>
      </Tooltip>
    )
  }

  return (
    <Flex vertical gap={10}>
      <Flex gap={12} align="center" wrap>
        <Input allowClear placeholder={t('Pattern, system or project…')} style={{ width: 280 }} value={q} onChange={(e) => setQ(e.target.value)} />
        <Checkbox checked={deep} onChange={(e) => setDeep(e.target.checked)}>{t('Index names too')}</Checkbox>
        <Select allowClear placeholder={t('Type')} style={{ width: 150 }} value={type} onChange={setType} options={types.map((v) => ({ value: v, label: t(TYPES[v] ?? v) }))} />
        <Select
          allowClear
          placeholder={t('Health')}
          style={{ width: 130 }}
          value={health}
          onChange={setHealth}
          options={['green', 'yellow', 'red'].map((v) => ({ value: v, label: t(v) }))}
        />
        <Flex gap={6} align="center">
          <Switch size="small" checked={bySystem} onChange={setBySystem} />
          {t('Group by system')}
        </Flex>
        <Button size="small" icon={<DownloadOutlined />} onClick={() => download(`index-patterns-${report.meta.cluster_name}.csv`, csv(visible))}>
          CSV
        </Button>
        <Typography.Text type="secondary">
          {t('{shown} of {total} patterns, {systems} systems', {
            shown: visible.length,
            total: report.groups.length,
            systems: new Set(visible.map((g) => g.system)).size,
          })}
        </Typography.Text>
      </Flex>
      <Table<Row>
        rowKey="key"
        size="small"
        dataSource={rows}
        pagination={{ pageSize: 50, hideOnSinglePage: true, showSizeChanger: false }}
        scroll={{ x: 2900 }}
        expandable={{
          indentSize: 18,
          expandedRowKeys: rows.filter((r) => r.children && !collapsed.has(r.key)).map((r) => r.key),
          onExpand: (expanded, row) =>
            setCollapsed((now) => {
              const next = new Set(now)
              if (expanded) next.delete(row.key)
              else next.add(row.key)
              return next
            }),
        }}
        onRow={(row) => ({ onClick: () => row.group && setOpen(row.group), style: row.group ? { cursor: 'pointer' } : undefined })}
        locale={{ emptyText: <Empty description={t('No index pattern matches.')} /> }}
        columns={[
          {
            title: t('Pattern'),
            key: 'name',
            fixed: 'left',
            width: 320,
            ellipsis: true,
            sorter: (a, b) => a.name.localeCompare(b.name),
            render: (_, row) =>
              row.children ? (
                <span style={{ whiteSpace: 'nowrap' }}>
                  <Typography.Text strong>{row.name}</Typography.Text>{' '}
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {t('{count} patterns', { count: row.children.length })}
                  </Typography.Text>
                </span>
              ) : (
                <Typography.Link title={row.name}>{row.name}</Typography.Link>
              ),
          },
          { title: t('System'), dataIndex: 'system', width: 150, ellipsis: true, sorter: (a, b) => a.system.localeCompare(b.system) },
          { title: t('Subsystem'), dataIndex: 'subsystem', width: 130, ellipsis: true, render: (v: string) => (v && v !== '-' ? v : '–') },
          {
            title: t('Project'),
            key: 'owners',
            width: 200,
            render: (_, row) => {
              const action = linkCell(row)
              return (
                <Flex gap={6} align="center" wrap>
                  {(row.owners.length > 0 || !action) && <Owners owners={row.owners} />}
                  {action}
                </Flex>
              )
            },
          },
          { title: t('Type'), dataIndex: 'granularity', width: 120, render: (v: string) => (v ? <Tag>{t(TYPES[v] ?? v)}</Tag> : null) },
          { title: t('Health'), dataIndex: 'health', width: 110, render: (v: string) => <HealthTag health={v} /> },
          { title: t('Indices'), dataIndex: 'index_count', width: 100, align: 'right', sorter: (a, b) => a.index_count - b.index_count, render: (v: number) => count(v) },
          { title: t('Primary shards'), dataIndex: 'pri_shards', width: 140, align: 'right', sorter: (a, b) => a.pri_shards - b.pri_shards, render: (v: number) => count(v) },
          { title: t('Replica shards'), dataIndex: 'rep_shards', width: 130, align: 'right', render: (v: number) => count(v) },
          { title: t('Total shards'), dataIndex: 'total_shards', width: 130, align: 'right', sorter: (a, b) => a.total_shards - b.total_shards, render: (v: number) => count(v) },
          { title: t('Documents'), dataIndex: 'docs', width: 130, align: 'right', sorter: (a, b) => a.docs - b.docs, render: (v: number) => count(v) },
          {
            title: t('Total size'),
            dataIndex: 'store_bytes',
            width: 130,
            align: 'right',
            defaultSortOrder: 'descend',
            sorter: (a, b) => a.store_bytes - b.store_bytes,
            render: (v: number) => bytes(v),
          },
          { title: t('Primary size'), dataIndex: 'pri_store_bytes', width: 130, align: 'right', sorter: (a, b) => a.pri_store_bytes - b.pri_store_bytes, render: (v: number) => bytes(v) },
          { title: t('Avg index size'), dataIndex: 'avg_index_bytes', width: 140, align: 'right', sorter: (a, b) => a.avg_index_bytes - b.avg_index_bytes, render: (v: number) => bytes(v) },
          { title: t('Avg primary shard'), dataIndex: 'avg_pri_shard_bytes', width: 150, align: 'right', sorter: (a, b) => a.avg_pri_shard_bytes - b.avg_pri_shard_bytes, render: (v: number) => bytes(v) },
          {
            title: t('Share'),
            dataIndex: 'pct',
            width: 140,
            align: 'right',
            sorter: (a, b) => a.pct - b.pct,
            render: (v: number) => (
              <Flex gap={6} align="center" justify="end">
                <div aria-hidden style={{ width: Math.max(2, Math.min(60, v * 0.6)), height: 6, borderRadius: 2, background: SERIES[0] }} />
                {v.toFixed(2)}%
              </Flex>
            ),
          },
          { title: t('Oldest index'), dataIndex: 'first', width: 280, ellipsis: true },
          { title: t('Newest index'), dataIndex: 'last', width: 280, ellipsis: true },
        ]}
      />
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        {t('Total shards = primaries × (1 + replicas). Total size includes replica copies; Avg index size = total size ÷ index count. Avg primary shard = primary size ÷ primary shards. Click a pattern to list its indices.')}{' '}
        {t('A data stream is listed under its own name. For logs-, metrics- and traces- data streams the system is the first word of the dataset: logs-orders.events-prod belongs to system orders.')}
      </Typography.Text>
      <MembersDrawer group={open} onClose={() => setOpen(null)} />
    </Flex>
  )
}

// ------------------------------------------------------------------ share of storage
function Share({ report, onPick }: { report: ClusterReport; onPick: (name: string) => void }) {
  const [by, setBy] = useState<'system' | 'pattern'>('system')
  const items =
    by === 'system'
      ? report.systems.map((s) => ({ name: s.system, pct: s.pct, size: s.store_bytes }))
      : report.groups.map((g) => ({ name: g.pattern, pct: g.pct, size: g.store_bytes }))
  const top = [...items].sort((a, b) => b.size - a.size).slice(0, 10)
  const rest = items.length > top.length ? Math.max(0, 100 - top.reduce((sum, i) => sum + i.pct, 0)) : 0
  const largest = top[0]?.pct || 1
  return (
    <Card
      size="small"
      title={t('Share of storage (primaries + replicas)')}
      extra={
        <Segmented
          size="small"
          value={by}
          onChange={(value) => setBy(value as 'system' | 'pattern')}
          options={[
            { value: 'system', label: t('By system') },
            { value: 'pattern', label: t('By pattern') },
          ]}
        />
      }
    >
      <Flex vertical gap={6}>
        {top.map((item) => (
          <Flex key={item.name} gap={10} align="center" style={{ cursor: 'pointer' }} onClick={() => onPick(item.name)}>
            <Typography.Text ellipsis style={{ width: 220 }}>
              {item.name}
            </Typography.Text>
            <div style={{ flex: 1, minWidth: 80 }}>
              <div aria-hidden style={{ width: `${Math.max(1, (100 * item.pct) / largest)}%`, height: 10, borderRadius: 4, background: SERIES[0] }} />
            </div>
            <Typography.Text style={{ width: 150, textAlign: 'end' }}>
              {item.pct.toFixed(1)}% · {bytes(item.size)}
            </Typography.Text>
          </Flex>
        ))}
        {rest > 0.05 && (
          <Typography.Text type="secondary">
            {by === 'system' ? t('Other systems: {pct}%', { pct: rest.toFixed(1) }) : t('Other patterns: {pct}%', { pct: rest.toFixed(1) })}
          </Typography.Text>
        )}
        {!top.length && <Empty description={t('No indices.')} />}
      </Flex>
    </Card>
  )
}

// ------------------------------------------------------------------ storage per month and year
function Growth({ report }: { report: ClusterReport }) {
  const [unit, setUnit] = useState<'month' | 'year'>('month')
  const [system, setSystem] = useState<string | undefined>()
  const [field, setField] = useState<'store_bytes' | 'pri_store_bytes'>('store_bytes')
  const periods: ReportPeriod[] = unit === 'month' ? report.timeline.months : report.timeline.years
  const key = field === 'store_bytes' ? 's' : 'p'
  const value = (p: ReportPeriod) => (system ? (p.by_system[system]?.[key] ?? 0) : p[field])
  const complete = periods.filter((p) => !p.partial)
  const recent = complete.slice(unit === 'month' ? -12 : -3)
  const average = recent.length ? recent.reduce((sum, p) => sum + value(p), 0) / recent.length : 0
  const last = complete.at(-1)
  const before = complete.at(-2)
  const largest = complete.reduce<ReportPeriod | undefined>((top, p) => (!top || value(p) > value(top) ? p : top), undefined)
  const now = report.meta.generated.slice(0, unit === 'month' ? 7 : 4)
  const current = periods.find((p) => p.period === now)
  const top = report.systems.slice(0, 3).map((s) => s.system)
  const series: BarSeries[] = system
    ? [{ name: system, values: periods.map(value), color: SERIES[0] ?? INK.muted }]
    : [
        ...top.map((name, i) => ({ name, values: periods.map((p) => p.by_system[name]?.[key] ?? 0), color: SERIES[i] ?? INK.muted })),
        {
          name: t('Other'),
          color: INK.muted,
          values: periods.map((p) => Math.max(0, p[field] - top.reduce((sum, name) => sum + (p.by_system[name]?.[key] ?? 0), 0))),
        },
      ].filter((s) => s.values.some((v) => v > 0))
  const sources = report.timeline.sources
  if (!report.timeline.months.length) return null
  return (
    <Card size="small" title={t('Storage growth: data per month of data')}>
      <Flex vertical gap={12}>
        <Flex gap={12} wrap align="center">
          <Segmented
            value={unit}
            onChange={(v) => setUnit(v as 'month' | 'year')}
            options={[
              { value: 'month', label: t('Per month') },
              { value: 'year', label: t('Per year') },
            ]}
          />
          <Select allowClear placeholder={t('All systems')} style={{ width: 200 }} value={system} onChange={setSystem} options={report.systems.map((s) => ({ value: s.system, label: s.system }))} showSearch />
          <Segmented
            value={field}
            onChange={(v) => setField(v as 'store_bytes' | 'pri_store_bytes')}
            options={[
              { value: 'store_bytes', label: t('With replicas') },
              { value: 'pri_store_bytes', label: t('Primary only') },
            ]}
          />
        </Flex>
        <Flex gap={10} wrap>
          {recent.length > 0 && (
            <Stat label={unit === 'month' ? t('Average per month') : t('Average per year')} value={bytes(average)} sub={unit === 'month' ? t('last {count} complete months', { count: recent.length }) : t('last {count} complete years', { count: recent.length })} />
          )}
          {last && (
            <Stat
              label={unit === 'month' ? t('Last complete month ({period})', { period: periodLabel(last.period) }) : t('Last complete year ({period})', { period: last.period })}
              value={bytes(value(last))}
              sub={before ? <>{change(value(last), value(before))} {t('vs {period}', { period: periodLabel(before.period) })}</> : undefined}
            />
          )}
          {largest && <Stat label={unit === 'month' ? t('Largest month') : t('Largest year')} value={bytes(value(largest))} sub={periodLabel(largest.period)} />}
          {current && <Stat label={t('{period} so far', { period: periodLabel(current.period) })} value={bytes(value(current))} sub={t('in progress')} />}
          {unit === 'month' && average > 0 && <Stat label={t('Projected next 12 months')} value={bytes(average * 12)} sub={t('at the average rate')} />}
        </Flex>
        <PeriodBarChart
          labels={periods.map((p) => periodLabel(p.period))}
          series={series}
          faded={periods.map((p) => p.partial)}
          format={bytes}
          ariaLabel={t('Storage per period')}
        />
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {t('Each index is counted in the month its data belongs to: the date in its name ({named} indices) or, when the name has no date, its creation date ({created} indices).', { named: sources.name ?? 0, created: sources.created ?? 0 })}{' '}
          {t('Only indices that exist today are counted, so data already deleted by retention is missing and older periods look smaller.')}{' '}
          {t('Faded bars are periods still in progress, or the year the data starts.')}
        </Typography.Text>
      </Flex>
    </Card>
  )
}

function Measured({ report }: { report: ClusterReport }) {
  const history = report.history
  const points = useMemo(() => history.map((h) => ({ at: Date.parse(`${h.time.replace(' ', 'T')}Z`), size: h.store_bytes })), [history])
  const first = points[0]
  const last = points.at(-1)
  if (!first || !last || points.length < 2) {
    return (
      <Card size="small" title={t('Measured size over time')}>
        <Typography.Text type="secondary">
          {report.meta.history_note ? t(report.meta.history_note) : t("ES Manager measures the cluster's size every day: the chart appears after two days.")}
        </Typography.Text>
      </Card>
    )
  }
  const days = (last.at - first.at) / 86_400_000
  const perMonth = days > 0 ? ((last.size - first.size) / days) * 30.44 : 0
  const signed = (v: number) => `${v >= 0 ? '+' : '−'}${bytes(Math.abs(v))}`
  return (
    <Card size="small" title={t('Measured size over time')}>
      <Flex vertical gap={12}>
        <Flex gap={10} wrap>
          <Stat label={t('Change in the period')} value={signed(last.size - first.size)} sub={t('{days} days', { days: Math.round(days) })} />
          <Stat label={t('Average growth per month')} value={signed(perMonth)} />
          <Stat label={t('Latest size')} value={bytes(last.size)} sub={date(new Date(last.at).toISOString())} />
        </Flex>
        <TimeSeriesChart timestamps={points.map((p) => p.at)} series={[{ name: t('Size'), values: points.map((p) => p.size) }]} format={bytes} area />
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {t("The cluster's size as ES Manager measured it, once a day. Unlike the chart above, it includes the effect of retention.")}
        </Typography.Text>
      </Flex>
    </Card>
  )
}

// ------------------------------------------------------------------ health and disk
function HealthAndDisk({ report }: { report: ClusterReport }) {
  const c = report.cluster
  if (!c) return null
  const usedPct = c.disk_total ? (100 * c.disk_used) / c.disk_total : 0
  const over = c.disk_nodes.some((n) => n.limit_pct != null && n.percent >= n.limit_pct)
  const runway = c.runway_days
  return (
    <Card size="small" title={t('Cluster health and disk')}>
      <Flex vertical gap={12}>
        <Flex gap={10} wrap>
          <Stat label={t('Health')} value={<HealthTag health={c.status} />} sub={<bdi dir="ltr">{t('nodes: {nodes} · data nodes: {data}', { nodes: count(c.nodes), data: count(c.data_nodes) })}</bdi>} />
          <Stat
            label={t('Active shards')}
            value={count(c.active_shards)}
            sub={[t('{count} primary', { count: count(c.active_primary_shards) }), c.relocating_shards ? t('{count} relocating', { count: c.relocating_shards }) : null, c.initializing_shards ? t('{count} initializing', { count: c.initializing_shards }) : null].filter(Boolean).join(', ')}
          />
          <Stat
            label={t('Unassigned shards')}
            value={<Typography.Text type={c.unassigned_shards ? 'warning' : undefined}>{count(c.unassigned_shards)}</Typography.Text>}
            sub={c.unassigned_shards ? t('replicas or primaries without a node') : t('none')}
          />
          {c.disk_total > 0 && (
            <Stat
              label={t('Disk used')}
              value={<Typography.Text type={over ? 'danger' : usedPct >= 70 ? 'warning' : undefined}>{`${bytes(c.disk_used)} (${usedPct.toFixed(1)}%)`}</Typography.Text>}
              sub={t('of {total} on data nodes', { total: bytes(c.disk_total) })}
            />
          )}
          {c.disk_total > 0 && (
            <Tooltip title={t('above it, Elasticsearch stops placing new shards on a node')}>
              <div>
                <Stat
                  label={t('Free before the low watermark')}
                  value={bytes(c.headroom_bytes)}
                  sub={<bdi>{watermarkText(c.watermark)}</bdi>}
                />
              </div>
            </Tooltip>
          )}
          {runway != null ? (
            <Stat
              label={t('Estimated time until the low watermark')}
              value={<Typography.Text type={runway < 90 ? 'danger' : runway < 180 ? 'warning' : undefined}>{runway > 3650 ? t('more than 10 years') : t('{count} days', { count: count(runway) })}</Typography.Text>}
              sub={
                c.growth_method === 'measured'
                  ? t('at {size} a day, measured over {days} days', { size: bytes(c.growth_per_day), days: c.growth_basis ?? 0 })
                  : t('at {size} a day, from data per month (ignores retention)', { size: bytes(c.growth_per_day) })
              }
            />
          ) : (
            c.growth_method === 'measured' && <Stat label={t('Estimated time until the low watermark')} value={t('not filling up')} />
          )}
        </Flex>
        {c.disk_nodes.length > 0 && (
          <Table
            rowKey="node"
            size="small"
            pagination={false}
            dataSource={c.disk_nodes}
            scroll={{ x: 900 }}
            columns={[
              { title: t('Node'), dataIndex: 'node' },
              { title: t('Host'), key: 'host', render: (_, n) => n.host || n.ip },
              { title: t('Shards'), dataIndex: 'shards', align: 'right' },
              { title: t('Index data'), dataIndex: 'indices_bytes', align: 'right', render: (v: number) => bytes(v) },
              { title: t('Disk used'), dataIndex: 'used_bytes', align: 'right', render: (v: number) => bytes(v) },
              { title: t('Disk free'), dataIndex: 'avail_bytes', align: 'right', render: (v: number) => bytes(v) },
              { title: t('Disk total'), dataIndex: 'total_bytes', align: 'right', render: (v: number) => bytes(v) },
              {
                title: t('Used'),
                key: 'used',
                render: (_, n) => {
                  const level = n.limit_pct != null && n.percent >= n.limit_pct ? 'error' : n.limit_pct != null && n.percent >= n.limit_pct - 15 ? 'warning' : 'normal'
                  return (
                    <Tooltip title={t('The low watermark of this node: {pct}%', { pct: n.limit_pct ?? '–' })}>
                      <Flex gap={8} align="center">
                        <div aria-hidden style={{ position: 'relative', width: 90, height: 8, borderRadius: 4, background: INK.grid }}>
                          <div style={{ width: `${Math.min(100, n.percent)}%`, height: 8, borderRadius: 4, background: level === 'error' ? '#d03b3b' : level === 'warning' ? '#fab219' : SERIES[0] }} />
                          {n.limit_pct != null && <div style={{ position: 'absolute', top: -2, insetInlineStart: `${n.limit_pct}%`, width: 2, height: 12, background: INK.secondary }} />}
                        </div>
                        <Typography.Text type={level === 'error' ? 'danger' : level === 'warning' ? 'warning' : undefined}>{n.percent.toFixed(1)}%</Typography.Text>
                      </Flex>
                    </Tooltip>
                  )
                },
              },
            ]}
          />
        )}
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {t('Disk figures include everything on the data path, not only Elasticsearch data. The mark on each bar is the node\'s low watermark.')}
        </Typography.Text>
      </Flex>
    </Card>
  )
}

/** The cluster report: every index by system, pattern and index, from what ES Manager collected. */
export function ReportTab({ clusterId }: { clusterId: number }) {
  const { hasRole } = useAuth()
  const admin = hasRole('admin')
  const [naming, setNaming] = useState(false)
  const [linking, setLinking] = useState<string | null>(null)
  const [q, setQ] = useState('')
  const report = useQuery({
    queryKey: ['cluster-report', clusterId],
    queryFn: async (): Promise<ClusterReport> =>
      unwrap(await api.GET('/api/clusters/{cluster_id}/report', { params: { path: { cluster_id: clusterId } } })),
  })
  if (report.isPending) return <Skeleton active />
  if (report.isError) return <Alert type="error" showIcon title={report.error.message} />
  const r = report.data
  const tot = r.totals
  const link = linking ? r.links.find((l) => l.system === linking) : undefined
  return (
    <Flex vertical gap={16}>
      <Flex justify="space-between" align="start" wrap gap={12}>
        <Flex vertical gap={2}>
          <Typography.Text type="secondary">
            {r.collected_at
              ? t('From what ES Manager collected {when} (indices are collected every 5 minutes). System = first word of the name, subsystem = second word.', { when: ago(r.collected_at) })
              : t('ES Manager has not collected this cluster yet.')}
          </Typography.Text>
          {r.meta.explicit_patterns.length > 0 && (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {t('Patterns of your own: {patterns}', { patterns: r.meta.explicit_patterns.join(', ') })}
            </Typography.Text>
          )}
        </Flex>
        <Flex gap={8} align="start" wrap>
          {admin && (
            <Button icon={<SettingOutlined />} onClick={() => setNaming(true)}>
              {t('Naming rule…')}
            </Button>
          )}
          <Tooltip title={t('One page with everything, to open anywhere, also offline. In your language.')}>
            <Button icon={<DownloadOutlined />} href={`/api/clusters/${clusterId}/report.html?lang=${language()}`} data-tour="report-download">
              {t('Download HTML')}
            </Button>
          </Tooltip>
          <ScanControl clusterId={clusterId} />
        </Flex>
      </Flex>
      <Flex gap={10} wrap data-tour="report-facts">
        <Stat label={t('Systems')} value={count(tot.systems)} />
        <Stat label={t('Patterns')} value={count(tot.patterns)} />
        <Stat label={t('Indices')} value={count(tot.index_count)} />
        <Stat label={t('Primary shards')} value={count(tot.pri_shards)} />
        <Stat label={t('Replica shards')} value={count(tot.rep_shards)} />
        <Stat label={t('Total size')} value={bytes(tot.store_bytes)} />
        <Stat label={t('Primary size')} value={bytes(tot.pri_store_bytes)} />
        <Stat label={t('Avg index size')} value={bytes(tot.avg_index_bytes)} />
        <Stat label={t('Documents')} value={count(tot.docs)} />
      </Flex>
      <HealthAndDisk report={r} />
      <Share report={r} onPick={setQ} />
      <div data-tour="report-patterns">
        <PatternsTable report={r} admin={admin} onLink={setLinking} q={q} setQ={setQ} />
      </div>
      <Growth report={r} />
      <Measured report={r} />
      <NamingModal open={naming} onClose={() => setNaming(false)} />
      <LinkModal system={linking} link={link} onClose={() => setLinking(null)} />
    </Flex>
  )
}
