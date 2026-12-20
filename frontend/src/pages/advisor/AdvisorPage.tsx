import { ReloadOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Card, Flex, Input, Select, Statistic, Tabs, Typography } from 'antd'
import { useState } from 'react'
import { useSearchParams } from 'react-router'

import { api, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { CATEGORY, type FindingFilters, FindingsTable } from '../../components/Findings'
import { ago } from '../../utils/format'
import { useProjects } from '../projects/ProjectsPage'
import { RulesTab } from './RulesTab'
import { t } from '../../i18n'

function Tiles() {
  const summary = useQuery({
    queryKey: ['advisor-summary'],
    queryFn: async () => unwrap(await api.GET('/api/advisor/summary')),
    refetchInterval: 60_000,
  })
  const s = summary.data
  return (
    <Flex gap={12} wrap>
      <Card size="small" style={{ minWidth: 150 }}>
        <Statistic title={t('Critical')} value={s?.open.critical ?? 0} />
      </Card>
      <Card size="small" style={{ minWidth: 150 }}>
        <Statistic title={t('Warnings')} value={s?.open.warning ?? 0} />
      </Card>
      <Card size="small" style={{ minWidth: 150 }}>
        <Statistic title={t('Suggestions')} value={s?.open.info ?? 0} />
      </Card>
      <Card size="small" style={{ minWidth: 150 }}>
        <Statistic title={t('Suppressed')} value={s?.suppressed ?? 0} />
      </Card>
      <Card size="small" style={{ minWidth: 150 }}>
        <Statistic title={t('Resolved this week')} value={s?.resolved_week ?? 0} />
      </Card>
    </Flex>
  )
}

function FindingsTab({ expandId }: { expandId?: number }) {
  const { hasRole } = useAuth()
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [filters, setFilters] = useState<FindingFilters>({ status: 'active' })
  const set = (patch: Partial<FindingFilters>) => setFilters((current) => ({ ...current, ...patch }))
  const fleet = useQuery({ queryKey: ['fleet'], queryFn: async () => unwrap(await api.GET('/api/fleet')) })
  const projects = useProjects()
  const summary = useQuery({
    queryKey: ['advisor-summary'],
    queryFn: async () => unwrap(await api.GET('/api/advisor/summary')),
  })
  const run = useMutation({
    mutationFn: async () => unwrap(await api.POST('/api/advisor/run')),
    onSuccess: (result) => {
      void message.success(t('Checked: {opened} new, {resolved} resolved', { opened: Number(result.opened), resolved: Number(result.resolved) }))
      void queryClient.invalidateQueries({ queryKey: ['findings'] })
      void queryClient.invalidateQueries({ queryKey: ['advisor-summary'] })
    },
    onError: (err) => void message.error(err.message),
  })
  const last = summary.data?.last_run as { at?: string; errors?: string[] } | null | undefined

  return (
    <Flex vertical gap={16}>
      <Tiles />
      <Flex gap={8} wrap align="center">
        <Select
          value={filters.status}
          style={{ width: 170 }}
          aria-label={t('Status')}
          options={[
            { value: 'active', label: t('Open and acknowledged') },
            { value: 'open', label: t('Open') },
            { value: 'acknowledged', label: t('Acknowledged') },
            { value: 'suppressed', label: t('Suppressed') },
            { value: 'resolved', label: t('Resolved') },
            { value: 'all', label: t('All') },
          ]}
          onChange={(value: FindingFilters['status']) => set({ status: value })}
        />
        <Select
          allowClear
          placeholder={t('Severity')}
          style={{ width: 140 }}
          aria-label={t('Severity')}
          options={['critical', 'warning', 'info'].map((s) => ({ value: s, label: s }))}
          onChange={(value?: FindingFilters['severity']) => set({ severity: value })}
        />
        <Select
          allowClear
          placeholder={t('Kind')}
          style={{ width: 160 }}
          aria-label={t('Kind')}
          options={Object.entries(CATEGORY).map(([value, label]) => ({ value, label: t(label) }))}
          onChange={(value?: string) => set({ category: value })}
        />
        <Select
          allowClear
          placeholder={t('Cluster')}
          style={{ width: 170 }}
          aria-label={t('Cluster')}
          options={fleet.data?.flatMap((env) => env.clusters.map((c) => ({ value: c.id, label: c.name })))}
          onChange={(value?: number) => set({ cluster_id: value })}
        />
        <Select
          allowClear
          placeholder={t('Project')}
          style={{ width: 160 }}
          aria-label={t('Project')}
          options={projects.data?.map((p) => ({ value: p.id, label: p.slug }))}
          onChange={(value?: number) => set({ project_id: value })}
        />
        <Input.Search
          allowClear
          placeholder={t('Search, e.g. an index name')}
          style={{ width: 240 }}
          onSearch={(value) => set({ q: value || undefined })}
        />
        <Flex gap={8} align="center" style={{ marginInlineStart: 'auto' }}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>{t('Last check {at}', { at: ago(last?.at) })}
          </Typography.Text>
          {hasRole('admin') && (
            <Button icon={<ReloadOutlined />} loading={run.isPending} onClick={() => run.mutate()}>{t('Check now')}</Button>
          )}
        </Flex>
      </Flex>
      {last?.errors && last.errors.length > 0 && (
        <Alert type="warning" showIcon title={t('Some checks failed in the last run')} description={last.errors.join('; ')} />
      )}
      <FindingsTable filters={filters} expandId={expandId} />
    </Flex>
  )
}

export function AdvisorPage() {
  const [params, setParams] = useSearchParams()
  const tab = params.get('tab') ?? 'findings'
  const finding = Number(params.get('finding')) || undefined
  const summary = useQuery({
    queryKey: ['advisor-summary'],
    queryFn: async () => unwrap(await api.GET('/api/advisor/summary')),
  })
  return (
    <>
      <Typography.Title level={2}>{t('Advisor')}</Typography.Title>
      <Typography.Paragraph type="secondary" style={{ maxWidth: 900 }}>
        {summary.data?.collection === 'automatic'
          ? t('Every 15 minutes ES Manager checks each cluster against best practices, from what it already collects: shards, lifecycle, mappings, index modes, resilience, security and ownership. Each finding says why it matters and how to fix it, as requests to run in Kibana Dev Tools: ES Manager never runs them.')
          : t('ES Manager checks the clusters against best practices when an admin presses Check now, from what the scans of each cluster stored (the check itself does not read the clusters): shards, lifecycle, mappings, index modes, resilience, security and ownership. Scan a cluster first to check it as it is now. Each finding says why it matters and how to fix it, as requests to run in Kibana Dev Tools: ES Manager never runs them.')}
      </Typography.Paragraph>
      <Tabs
        activeKey={tab}
        onChange={(key) => setParams({ tab: key }, { replace: true })}
        items={[
          { key: 'findings', label: t('Findings'), children: <FindingsTab expandId={finding} /> },
          { key: 'rules', label: t('Rules'), children: <RulesTab /> },
        ]}
      />
    </>
  )
}
