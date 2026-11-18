import { useQuery } from '@tanstack/react-query'
import { Flex, Input, Select, Tabs, Typography } from 'antd'
import { useState } from 'react'
import { useSearchParams } from 'react-router'

import { api, unwrap } from '../../api/client'
import { type ActivityFilters, ActivityTable } from '../../components/ActivityTable'
import { AuditEventsTab } from './AuditEventsTab'
import { AuditNotice } from './AuditTags'
import { PrincipalDrawer } from './PrincipalDrawer'
import { WhoTab } from './WhoTab'

const KINDS = [
  { value: 'index.', label: 'Indices (created, deleted, mapping, settings, lifecycle)' },
  { value: 'index.mapping_changed', label: 'Mapping changes' },
  { value: 'alias.', label: 'Aliases' },
  { value: 'data_stream.', label: 'Data streams' },
  { value: 'index_template.', label: 'Index templates' },
  { value: 'component_template.', label: 'Component templates' },
  { value: 'ilm_policy.', label: 'Lifecycle policies' },
  { value: 'cluster', label: 'Cluster (health, version, settings, reachability)' },
  { value: 'node.', label: 'Nodes' },
  { value: 'user.', label: 'Users' },
  { value: 'role', label: 'Roles and role mappings' },
  { value: 'api_key.', label: 'API keys' },
  { value: 'snapshot', label: 'Snapshots' },
]

function ChangesTab({ who, onPrincipal }: { who?: string; onPrincipal: (key: string) => void }) {
  const [filters, setFilters] = useState<ActivityFilters>({ who })
  const fleet = useQuery({ queryKey: ['fleet'], queryFn: async () => unwrap(await api.GET('/api/fleet')) })
  const set = (patch: Partial<ActivityFilters>) => setFilters((current) => ({ ...current, ...patch }))

  return (
    <>
      <Flex gap={8} wrap style={{ marginBottom: 16 }}>
        <Select
          allowClear
          placeholder="Environment"
          style={{ width: 160 }}
          options={fleet.data?.map((env) => ({ value: env.slug, label: env.name }))}
          onChange={(value?: string) => set({ environment: value })}
        />
        <Select
          allowClear
          placeholder="Cluster"
          style={{ width: 180 }}
          options={fleet.data?.flatMap((env) => env.clusters.map((c) => ({ value: c.id, label: c.name })))}
          onChange={(value?: number) => set({ cluster_id: value })}
        />
        <Select
          allowClear
          placeholder="Severity"
          style={{ width: 140 }}
          options={['critical', 'warning', 'info'].map((s) => ({ value: s, label: s }))}
          onChange={(value?: ActivityFilters['severity']) => set({ severity: value })}
        />
        <Select
          allowClear
          placeholder="What changed"
          style={{ width: 300 }}
          options={KINDS}
          onChange={(value?: string) => set({ kind: value })}
        />
        <Input.Search
          allowClear
          placeholder="Who (user or API key)"
          defaultValue={who}
          style={{ width: 220 }}
          onSearch={(value) => set({ who: value || undefined })}
        />
        <Input.Search
          allowClear
          placeholder="Search, e.g. an index name"
          style={{ width: 260 }}
          onSearch={(value) => set({ q: value || undefined })}
        />
      </Flex>
      <ActivityTable filters={filters} onPrincipal={onPrincipal} />
    </>
  )
}

export function ActivityPage() {
  const [params, setParams] = useSearchParams()
  const [principal, setPrincipal] = useState<string | null>(null)
  const tab = params.get('tab') ?? 'changes'
  const who = params.get('who') ?? undefined

  return (
    <>
      <Typography.Title level={2}>Activity</Typography.Title>
      <Flex vertical gap={8} style={{ marginBottom: 8 }}>
        <Typography.Paragraph type="secondary" style={{ marginBottom: 0 }}>
          Every change in every cluster, and who made it; what each user and API key does, and what was refused.
          Who did what comes from the clusters' security audit logs.
        </Typography.Paragraph>
        <AuditNotice />
      </Flex>
      <Tabs
        activeKey={tab}
        onChange={(key) => setParams({ tab: key }, { replace: true })}
        destroyOnHidden
        items={[
          {
            key: 'changes',
            label: 'Changes',
            children: <ChangesTab key={who ?? ''} who={who} onPrincipal={setPrincipal} />,
          },
          { key: 'who', label: 'Who did what', children: <WhoTab onPrincipal={setPrincipal} /> },
          { key: 'events', label: 'Audit events', children: <AuditEventsTab onPrincipal={setPrincipal} /> },
        ]}
      />
      <PrincipalDrawer principalKey={principal} onClose={() => setPrincipal(null)} />
    </>
  )
}
