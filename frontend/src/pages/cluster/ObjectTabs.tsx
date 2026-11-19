import { CrownFilled, WarningFilled } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Card, Drawer, Flex, Segmented, Switch, Table, Tag, Tooltip, Typography } from 'antd'
import { type ReactNode, useState } from 'react'

import { api, type EsObjectInfo, unwrap } from '../../api/client'
import { STATUS } from '../../theme/viz'
import { ago, dateTime } from '../../utils/format'
import { t } from '../../i18n'

function useObjects(clusterId: number, kind: string, includeBuiltin = false) {
  return useQuery({
    queryKey: ['objects', clusterId, kind, includeBuiltin],
    queryFn: async (): Promise<EsObjectInfo[]> =>
      unwrap(
        await api.GET('/api/clusters/{cluster_id}/objects', {
          params: { path: { cluster_id: clusterId }, query: { kind, include_builtin: includeBuiltin } },
        }),
      ),
  })
}

/** The full definition of one object, as Elasticsearch returned it. */
function DefinitionDrawer({ clusterId, object, onClose }: { clusterId: number; object: EsObjectInfo | null; onClose: () => void }) {
  const detail = useQuery({
    queryKey: ['object', clusterId, object?.kind, object?.name],
    enabled: object !== null,
    queryFn: async () =>
      unwrap(
        await api.GET('/api/clusters/{cluster_id}/objects/{kind}/{name}', {
          params: { path: { cluster_id: clusterId, kind: object?.kind ?? '', name: object?.name ?? '' } },
        }),
      ),
  })
  return (
    <Drawer open={object !== null} onClose={onClose} size="large" title={object ? `${object.label}: ${object.name}` : ''}>
      <pre style={{ fontSize: 12, whiteSpace: 'pre-wrap', margin: 0 }}>
        {detail.data ? JSON.stringify((detail.data as Record<string, unknown>).body, null, 2) : t('Loading…')}
      </pre>
    </Drawer>
  )
}

function ObjectTable({
  clusterId,
  kind,
  columns,
  empty,
}: {
  clusterId: number
  kind: string
  columns: { title: string; render: (o: EsObjectInfo) => ReactNode }[]
  empty: string
}) {
  const [builtin, setBuiltin] = useState(false)
  const [open, setOpen] = useState<EsObjectInfo | null>(null)
  const objects = useObjects(clusterId, kind, builtin)
  return (
    <Flex vertical gap={10}>
      <Flex gap={6} align="center">
        <Switch size="small" checked={builtin} onChange={setBuiltin} />
        <Typography.Text type="secondary">{t("Include Elastic's built-in definitions")}</Typography.Text>
      </Flex>
      <Table<EsObjectInfo>
        rowKey="name"
        size="small"
        loading={objects.isPending}
        dataSource={objects.data}
        pagination={{ pageSize: 25, hideOnSinglePage: true }}
        locale={{ emptyText: empty }}
        onRow={(o) => ({ onClick: () => setOpen(o), style: { cursor: 'pointer' } })}
        columns={[
          {
            title: t('Name'),
            key: 'name',
            render: (_, o) => (
              <Flex gap={6} align="center" wrap>
                <Typography.Text>{o.name}</Typography.Text>
                {o.builtin && <Tag>{t('built-in')}</Tag>}
                {o.managed_by_esm && <Tag color="blue">{t('ES Manager')}</Tag>}
              </Flex>
            ),
          },
          ...columns.map((c) => ({ title: c.title, key: c.title, render: (_: unknown, o: EsObjectInfo) => c.render(o) })),
          { title: t('Known since'), key: 'since', render: (_, o) => <Tooltip title={dateTime(o.first_seen_at)}>{ago(o.first_seen_at)}</Tooltip> },
        ]}
      />
      <DefinitionDrawer clusterId={clusterId} object={open} onClose={() => setOpen(null)} />
    </Flex>
  )
}

const list = (value: unknown) => (Array.isArray(value) ? value.join(', ') : value == null ? '–' : String(value))

export function TemplatesTab({ clusterId }: { clusterId: number }) {
  const [kind, setKind] = useState('index_template')
  return (
    <Flex vertical gap={12}>
      <Segmented
        value={kind}
        onChange={(v) => setKind(String(v))}
        options={[
          { label: t('Index templates'), value: 'index_template' },
          { label: t('Component templates'), value: 'component_template' },
          { label: t('Legacy templates'), value: 'legacy_template' },
        ]}
      />
      {kind === 'index_template' && (
        <ObjectTable
          clusterId={clusterId}
          kind={kind}
          empty={t('No custom index templates')}
          columns={[
            { title: t('Patterns'), render: (o) => list(o.summary.patterns) },
            { title: t('Priority'), render: (o) => list(o.summary.priority) },
            { title: t('Data stream'), render: (o) => (o.summary.data_stream ? t('yes') : t('no')) },
            { title: t('Composed of'), render: (o) => list(o.summary.composed_of) },
          ]}
        />
      )}
      {kind === 'component_template' && (
        <ObjectTable
          clusterId={clusterId}
          kind={kind}
          empty={t('No custom component templates')}
          columns={[
            {
              title: t('Contains'),
              render: (o) =>
                [o.summary.has_settings ? 'settings' : null, o.summary.has_mappings ? 'mappings' : null].filter(Boolean).join(' + ') || '–',
            },
          ]}
        />
      )}
      {kind === 'legacy_template' && (
        <ObjectTable
          clusterId={clusterId}
          kind={kind}
          empty={t('No legacy templates (good: they are deprecated)')}
          columns={[
            { title: t('Patterns'), render: (o) => list(o.summary.patterns) },
            { title: t('Order'), render: (o) => list(o.summary.order) },
          ]}
        />
      )}
    </Flex>
  )
}

export function LifecycleTab({ clusterId }: { clusterId: number }) {
  return (
    <ObjectTable
      clusterId={clusterId}
      kind="ilm_policy"
      empty={t('No custom lifecycle policies')}
      columns={[
        { title: t('Phases'), render: (o) => <Flex gap={2}>{(o.summary.phases as string[] | undefined)?.map((p) => <Tag key={p}>{p}</Tag>)}</Flex> },
        { title: t('Deletes data after'), render: (o) => list(o.summary.delete_after ?? t('never')) },
        {
          title: t('Used by'),
          render: (o) => {
            const used = (o.info.in_use ?? {}) as Record<string, number>
            const indices = used.indices ?? 0
            return indices ? t('{count} indices', { count: indices }) : <Typography.Text type="secondary">{t('unused')}</Typography.Text>
          },
        },
      ]}
    />
  )
}

interface SnapshotSummary {
  snapshot: string
  state: string
  end_time?: string
  failures?: number
}

export function SnapshotsTab({ clusterId }: { clusterId: number }) {
  return (
    <Flex vertical gap={16}>
      <Card size="small" title={t('Snapshot repositories and their latest snapshots')}>
        <ObjectTable
          clusterId={clusterId}
          kind="snapshot_repository"
          empty={t('No snapshot repository: this cluster has no backups')}
          columns={[
            { title: t('Type'), render: (o) => list(o.summary.type) },
            {
              title: t('Latest snapshot'),
              render: (o) => {
                const latest = ((o.info.recent ?? []) as SnapshotSummary[])[0]
                if (!latest) return <Typography.Text type="secondary">{t('none yet')}</Typography.Text>
                const ok = latest.state === 'SUCCESS'
                return (
                  <span>
                    <Tag color={ok ? 'success' : 'warning'} icon={ok ? undefined : <WarningFilled />}>
                      {latest.state.toLowerCase()}
                    </Tag>
                    {latest.snapshot} · {ago(latest.end_time)}
                  </span>
                )
              },
            },
          ]}
        />
      </Card>
      <Card size="small" title={t('Snapshot policies (SLM)')}>
        <ObjectTable
          clusterId={clusterId}
          kind="slm_policy"
          empty={t('No snapshot policy: backups are not scheduled')}
          columns={[
            { title: t('Schedule'), render: (o) => list(o.summary.schedule) },
            { title: t('Repository'), render: (o) => list(o.summary.repository) },
            {
              title: t('Last success'),
              render: (o) => {
                const last = o.info.last_success as { time?: number } | null | undefined
                return last?.time ? ago(new Date(last.time).toISOString()) : t('never')
              },
            },
          ]}
        />
      </Card>
    </Flex>
  )
}

export function SecurityTab({ clusterId }: { clusterId: number }) {
  const [kind, setKind] = useState('user')
  const superuser = (roles: unknown) =>
    Array.isArray(roles) && roles.includes('superuser') ? (
      <Tag color="warning" icon={<CrownFilled />}>{t('superuser')}</Tag>
    ) : null
  return (
    <Flex vertical gap={12}>
      <Segmented
        value={kind}
        onChange={(v) => setKind(String(v))}
        options={[
          { label: t('Users'), value: 'user' },
          { label: t('Roles'), value: 'role' },
          { label: t('Role mappings'), value: 'role_mapping' },
          { label: t('API keys'), value: 'api_key' },
        ]}
      />
      {kind === 'user' && (
        <ObjectTable
          clusterId={clusterId}
          kind="user"
          empty={t('No custom users')}
          columns={[
            { title: t('Full name'), render: (o) => list(o.summary.full_name) },
            { title: t('Roles'), render: (o) => <Flex gap={4} wrap>{superuser(o.summary.roles)}{list(o.summary.roles)}</Flex> },
            { title: t('Enabled'), render: (o) => (o.summary.enabled === false ? t('no') : t('yes')) },
          ]}
        />
      )}
      {kind === 'role' && (
        <ObjectTable
          clusterId={clusterId}
          kind="role"
          empty={t('No custom roles')}
          columns={[
            { title: t('Cluster privileges'), render: (o) => list(o.summary.cluster) },
            { title: t('Index patterns'), render: (o) => list((o.summary.indices as unknown[] | undefined)?.flat()) },
          ]}
        />
      )}
      {kind === 'role_mapping' && (
        <ObjectTable
          clusterId={clusterId}
          kind="role_mapping"
          empty={t('No role mappings')}
          columns={[
            { title: t('Roles'), render: (o) => list(o.summary.roles) },
            { title: t('Enabled'), render: (o) => (o.summary.enabled === false ? t('no') : t('yes')) },
          ]}
        />
      )}
      {kind === 'api_key' && (
        <ObjectTable
          clusterId={clusterId}
          kind="api_key"
          empty={t('No active API keys')}
          columns={[
            { title: t('Key name'), render: (o) => list(o.summary.name) },
            { title: t('Owner'), render: (o) => list(o.summary.owner) },
            { title: t('Created'), render: (o) => (o.summary.creation ? dateTime(o.summary.creation as number) : '–') },
            {
              title: t('Expires'),
              render: (o) =>
                o.summary.expiration ? (
                  dateTime(o.summary.expiration as number)
                ) : (
                  <Tooltip title={t('A key that never expires stays valid if it leaks. Prefer an expiry.')}>
                    <span>
                      <WarningFilled style={{ color: STATUS.warning, marginInlineEnd: 4 }} />
                      {t('never')}
                    </span>
                  </Tooltip>
                ),
            },
          ]}
        />
      )}
    </Flex>
  )
}

export function SettingsTab({ clusterId }: { clusterId: number }) {
  const settings = useQuery({
    queryKey: ['object', clusterId, 'cluster_settings', 'cluster'],
    queryFn: async () =>
      unwrap(
        await api.GET('/api/clusters/{cluster_id}/objects/{kind}/{name}', {
          params: { path: { cluster_id: clusterId, kind: 'cluster_settings', name: 'cluster' } },
        }),
      ),
  })
  const body = ((settings.data as Record<string, unknown> | undefined)?.body ?? {}) as Record<string, Record<string, unknown>>
  const rows = (['persistent', 'transient'] as const).flatMap((scope) =>
    Object.entries(body[scope] ?? {}).map(([key, value]) => ({ key: `${scope}:${key}`, scope, setting: key, value: String(value) })),
  )
  return (
    <Flex vertical gap={8}>
      <Typography.Text type="secondary">{t('Settings changed from their defaults with the cluster settings API. Transient settings are lost on a full cluster restart.')}</Typography.Text>
      <Table
        rowKey="key"
        size="small"
        loading={settings.isPending}
        dataSource={rows}
        pagination={false}
        locale={{ emptyText: t('All cluster settings are at their defaults') }}
        columns={[
          { title: t('Setting'), dataIndex: 'setting', render: (s: string) => <Typography.Text code>{s}</Typography.Text> },
          { title: t('Value'), dataIndex: 'value' },
          { title: t('Scope'), dataIndex: 'scope', render: (s: string) => <Tag color={s === 'transient' ? 'warning' : undefined}>{s}</Tag> },
        ]}
      />
    </Flex>
  )
}
