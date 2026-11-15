import { useQuery } from '@tanstack/react-query'
import { Flex, Input, Select, Typography } from 'antd'
import { useState } from 'react'

import { api, unwrap } from '../api/client'
import { type ActivityFilters, ActivityTable } from '../components/ActivityTable'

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

export function ActivityPage() {
  const [filters, setFilters] = useState<ActivityFilters>({})
  const fleet = useQuery({ queryKey: ['fleet'], queryFn: async () => unwrap(await api.GET('/api/fleet')) })
  const set = (patch: Partial<ActivityFilters>) => setFilters((current) => ({ ...current, ...patch }))

  return (
    <>
      <Typography.Title level={2}>Activity</Typography.Title>
      <Typography.Paragraph type="secondary">
        Every change detected in every cluster. Who made each change (from the security audit logs) is added in
        milestone M6.
      </Typography.Paragraph>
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
          placeholder="Search, e.g. an index name"
          style={{ width: 260 }}
          onSearch={(value) => set({ q: value || undefined })}
        />
      </Flex>
      <ActivityTable filters={filters} />
    </>
  )
}
