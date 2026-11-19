import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Card, Descriptions, Drawer, Empty, Flex, Select, Skeleton, Statistic, Table, Tag, Typography } from 'antd'
import { useState } from 'react'
import { Link } from 'react-router'

import { type AuditPrincipal, api, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { ChartCard, type RangeName, RangeSelect } from '../../components/TimeSeriesChart'
import { ago, count, dateTime } from '../../utils/format'
import { useProjects } from '../projects/ProjectsPage'
import { CATEGORY, KindTag, PrincipalLabel, RefusedCount } from './AuditTags'
import { timelineSeries } from './WhoTab'
import { msg, t } from '../../i18n'

const SOURCE_TEXT: Record<string, string> = {
  assigned: msg('assigned by an admin'),
  metadata: msg('from its metadata'),
  role: msg('from its roles'),
  directory: msg("from the project's AD groups"),
}

function ProjectRow({ principal }: { principal: AuditPrincipal }) {
  const { hasRole } = useAuth()
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const projects = useProjects()
  const assign = useMutation({
    mutationFn: async (projectId: number | null) =>
      unwrap(
        await api.PUT('/api/audit/principals/{key}/project', {
          params: { path: { key: principal.key } },
          body: { project_id: projectId },
        }),
      ),
    onSuccess: () => {
      void message.success(t('Saved'))
      void queryClient.invalidateQueries({ queryKey: ['audit-principal', principal.key] })
      void queryClient.invalidateQueries({ queryKey: ['audit-summary'] })
    },
  })
  const project = principal.project
  return (
    <Flex gap={8} align="center" wrap>
      {project ? (
        <>
          <Link to={`/projects/${project.id}`}>
            <Tag color="blue">{project.slug}</Tag>
          </Link>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {SOURCE_TEXT[project.source] ? t(SOURCE_TEXT[project.source] ?? '') : project.source}: {project.detail}
          </Typography.Text>
        </>
      ) : (
        <Typography.Text type="secondary">{t('No project found from its metadata, roles or AD groups.')}</Typography.Text>
      )}
      {hasRole('admin') && (
        <Select
          size="small"
          allowClear
          placeholder={t('Assign to a project')}
          style={{ width: 220 }}
          aria-label={t('Assign to a project')}
          loading={assign.isPending}
          value={project?.source === 'assigned' ? project.id : undefined}
          options={projects.data?.map((p) => ({ value: p.id, label: `${p.slug} (${p.name})` }))}
          onChange={(value?: number) => assign.mutate(value ?? null)}
        />
      )}
    </Flex>
  )
}

/** One user or API key: what it did, where, from which machines, and which project it belongs to. */
export function PrincipalDrawer({ principalKey, onClose }: { principalKey: string | null; onClose: () => void }) {
  const [range, setRange] = useState<RangeName>('7d')
  const detail = useQuery({
    queryKey: ['audit-principal', principalKey, range],
    enabled: !!principalKey,
    queryFn: async () =>
      unwrap(
        await api.GET('/api/audit/principals/{key}', {
          params: { path: { key: principalKey ?? '' }, query: { range } },
        }),
      ),
  })
  const p = detail.data

  return (
    <Drawer
      open={!!principalKey}
      onClose={onClose}
      width={880}
      title={p ? <PrincipalLabel name={p.name} type={p.type} owner={p.owner} /> : t('Loading…')}
      extra={<RangeSelect value={range} onChange={setRange} />}
      destroyOnHidden
    >
      {detail.isPending && <Skeleton active />}
      {detail.isError && <Alert type="error" showIcon title={detail.error.message} />}
      {p && (
        <Flex vertical gap={16}>
          {!p.configured && <Alert type="info" showIcon title={t('Set up the telemetry store to see what it did.')} />}
          {p.error && <Alert type="error" showIcon title={p.error} />}
          <ProjectRow principal={p} />
          <Flex gap={12} wrap>
            <Card size="small" style={{ minWidth: 160 }}>
              <Statistic title={t('Requests')} value={count(p.requests)} />
            </Card>
            <Card size="small" style={{ minWidth: 160 }}>
              <Statistic title={t('Refused')} value={count(p.denied)} />
            </Card>
            <Card size="small" style={{ minWidth: 160 }}>
              <Statistic title={t('Failed sign-ins')} value={count(p.failed)} />
            </Card>
          </Flex>
          {p.timeline && (
            <ChartCard
              title={t('Requests')}
              data={{ configured: true, ...timelineSeries(p.timeline) }}
              lines={[
                { field: 'requests', name: t('Requests') },
                { field: 'refused', name: t('Refused or failed') },
              ]}
              format={count}
            />
          )}
          {p.accounts.length > 0 && (
            <Card size="small" title={p.type === 'api_key' ? t('The API key') : t('The account')}>
              {p.accounts.map((account) => (
                <Descriptions key={account.cluster_id} size="small" column={2} title={account.cluster}>
                  {Object.entries(account.details).map(([field, value]) => (
                    <Descriptions.Item key={field} label={field.replace('_', ' ')}>
                      {field === 'creation' || field === 'expiration'
                        ? dateTime(value as number)
                        : Array.isArray(value)
                          ? (value as unknown[]).join(', ') || '–'
                          : typeof value === 'object'
                            ? JSON.stringify(value)
                            : String(value)}
                    </Descriptions.Item>
                  ))}
                </Descriptions>
              ))}
            </Card>
          )}
          <Card size="small" title={t('Where it was seen')}>
            <Table
              size="small"
              rowKey="cluster_id"
              pagination={false}
              dataSource={p.seen}
              locale={{ emptyText: t('Not seen in the audit logs read so far.') }}
              columns={[
                { title: t('Cluster'), dataIndex: 'cluster' },
                { title: t('Last seen'), dataIndex: 'last_seen_at', render: (v: string) => ago(v) },
                { title: t('From'), dataIndex: 'last_ip', render: (v: string | null) => v ?? '–' },
                { title: t('Roles'), dataIndex: 'roles', render: (v: string[]) => v.join(', ') || '–' },
                {
                  title: t('Last refused / failed'),
                  key: 'bad',
                  render: (_, row) =>
                    row.last_denied_at || row.last_failed_at
                      ? `${row.last_denied_at ? ago(row.last_denied_at) : '–'} / ${row.last_failed_at ? ago(row.last_failed_at) : '–'}`
                      : '–',
                },
                { title: t('First seen'), dataIndex: 'first_seen_at', render: (v: string) => dateTime(v) },
              ]}
            />
          </Card>
          <Card size="small" title={t('What it did')}>
            <Table
              size="small"
              rowKey="action"
              pagination={{ pageSize: 8, size: 'small' }}
              dataSource={p.actions}
              columns={[
                {
                  title: t('Action'),
                  dataIndex: 'action',
                  render: (v: string) => <Typography.Text code>{v}</Typography.Text>,
                },
                { title: t('Kind'), dataIndex: 'category', render: (v: string | null) => (v ? t(CATEGORY[v] ?? v) : '–') },
                { title: t('Requests'), dataIndex: 'requests', align: 'right', render: (v: number) => count(v) },
                { title: t('Refused'), dataIndex: 'denied', align: 'right', render: (v: number) => <RefusedCount value={v} /> },
              ]}
            />
          </Card>
          <Flex gap={16} wrap>
            <Card size="small" title={t('Data it used')} style={{ flex: '2 1 420px' }}>
              <Table
                size="small"
                rowKey={(row) => `${row.cluster_id}:${row.family_key}`}
                pagination={{ pageSize: 6, size: 'small' }}
                dataSource={p.targets}
                locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('No index patterns')} /> }}
                columns={[
                  {
                    title: t('Index pattern'),
                    key: 'name',
                    render: (_, row) =>
                      row.family_id ? <Link to={`/catalog/families/${row.family_id}`}>{row.name}</Link> : row.name,
                  },
                  { title: t('Cluster'), dataIndex: 'cluster' },
                  { title: t('Requests'), dataIndex: 'requests', align: 'right', render: (v: number) => count(v) },
                ]}
              />
            </Card>
            <Card size="small" title={t('From')} style={{ flex: '1 1 260px' }}>
              <Table
                size="small"
                rowKey="ip"
                pagination={{ pageSize: 6, size: 'small' }}
                dataSource={p.ips}
                columns={[
                  { title: t('Address'), dataIndex: 'ip' },
                  { title: t('Requests'), dataIndex: 'requests', align: 'right', render: (v: number) => count(v) },
                  { title: t('Last'), dataIndex: 'last_seen', render: (v: string | null) => ago(v) },
                ]}
              />
            </Card>
          </Flex>
          <Card
            size="small"
            title={t('Recent audit events')}
            extra={<Link to={`/activity?tab=changes&who=${encodeURIComponent(p.name)}`}>{t('Its changes in the timeline')}</Link>}
          >
            {(p.events ?? []).length === 0 ? (
              <Typography.Text type="secondary">{t('No changes, refusals or failed sign-ins in this time.')}</Typography.Text>
            ) : (
              <Flex vertical gap={6}>
                {(p.events ?? []).map((event) => (
                  <Flex key={event.id} gap={8} align="baseline" wrap>
                    <Typography.Text type="secondary" style={{ minWidth: 90, fontSize: 12 }}>
                      {ago(event.ts)}
                    </Typography.Text>
                    <KindTag kind={event.kind} />
                    <Typography.Text>{event.summary}</Typography.Text>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {event.cluster}
                    </Typography.Text>
                  </Flex>
                ))}
              </Flex>
            )}
          </Card>
        </Flex>
      )}
    </Drawer>
  )
}
