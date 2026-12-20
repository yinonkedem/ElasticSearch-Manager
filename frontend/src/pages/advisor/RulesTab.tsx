import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, App, Button, Flex, InputNumber, Select, Switch, Table, Tag, Typography } from 'antd'
import { useState } from 'react'

import { type AdvisorRule, api, unwrap } from '../../api/client'
import { useAuth } from '../../auth/AuthContext'
import { msg, t } from '../../i18n'

/** Words for the rules' settings; anything else shows its own name. */
const VALUE_LABEL: Record<string, string> = {
  small_gb: msg('Small below (GB per shard)'),
  warn_primaries: msg('Warning from (primary shards)'),
  max_gb: msg('Largest shard (GB)'),
  max_docs: msg('Most documents per shard'),
  warn_ratio: msg('Warning at (share)'),
  critical_ratio: msg('Critical at (share)'),
  ratio: msg('Ratio'),
  min_difference: msg('At least (shards apart)'),
  slack_days: msg('Grace (days)'),
  age_factor: msg('Older than (times max_age)'),
  size_factor: msg('Bigger than (times max size)'),
  warn_gb: msg('Warning from (GB)'),
  warn_indices: msg('Warning from (indices)'),
  fields_per_week: msg('New fields in a week'),
  min_fields: msg('From (fields)'),
  max_used_ratio: msg('Used at most (share)'),
  min_days: msg('Watched at least (days)'),
  low_pct: msg('Warning at (%)'),
  high_pct: msg('Critical at (%)'),
  pct: msg('At (%)'),
  stale_hours: msg('Late after (hours)'),
  warn_days: msg('Warning (days before)'),
  critical_days: msg('Critical (days before)'),
  minutes: msg('After (minutes)'),
  allowed: msg('Allowed'),
  days: msg('Unused for (days)'),
  min_bytes: msg('From (bytes)'),
  min_gb: msg('From (GB)'),
  quiet_days: msg('No writes for (days)'),
  min_segments: msg('From (segments per shard)'),
}

function RuleEditor({ rule, environments }: { rule: AdvisorRule; environments: string[] }) {
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const [values, setValues] = useState<Record<string, unknown>>(rule.values)
  const [offIn, setOffIn] = useState<string[]>(rule.off_in)
  const save = useMutation({
    mutationFn: async (body: { enabled: boolean; off_in: string[]; values: Record<string, unknown> }) =>
      unwrap(await api.PUT('/api/advisor/rules/{key}', { params: { path: { key: rule.key } }, body })),
    onSuccess: () => {
      void message.success(t('Saved and checked again'))
      void queryClient.invalidateQueries({ queryKey: ['advisor-rules'] })
      void queryClient.invalidateQueries({ queryKey: ['findings'] })
      void queryClient.invalidateQueries({ queryKey: ['advisor-summary'] })
    },
    onError: (err) => void message.error(err.message),
  })
  return (
    <Flex vertical gap={8} style={{ maxWidth: 900 }}>
      <Typography.Text>{rule.description}</Typography.Text>
      <Flex gap={16} wrap align="end">
        {Object.entries(rule.defaults).map(([name, fallback]) => (
          <Flex key={name} vertical gap={2}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {VALUE_LABEL[name] ? t(VALUE_LABEL[name] ?? '') : name}
            </Typography.Text>
            {Array.isArray(fallback) ? (
              <Select
                mode="tags"
                style={{ minWidth: 220 }}
                aria-label={VALUE_LABEL[name] ? t(VALUE_LABEL[name] ?? '') : name}
                value={(values[name] as string[]) ?? []}
                onChange={(next: string[]) => setValues((v) => ({ ...v, [name]: next }))}
              />
            ) : (
              <InputNumber
                min={0}
                aria-label={VALUE_LABEL[name] ? t(VALUE_LABEL[name] ?? '') : name}
                value={values[name] as number}
                onChange={(next) => setValues((v) => ({ ...v, [name]: next ?? fallback }))}
              />
            )}
          </Flex>
        ))}
        <Flex vertical gap={2}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>{t('Not in these environments')}</Typography.Text>
          <Select
            mode="multiple"
            allowClear
            style={{ minWidth: 220 }}
            aria-label={t('Not in these environments')}
            value={offIn}
            options={environments.map((e) => ({ value: e, label: e }))}
            onChange={setOffIn}
          />
        </Flex>
        <Button type="primary" loading={save.isPending} onClick={() => save.mutate({ enabled: rule.enabled, off_in: offIn, values })}>{t('Save')}</Button>
      </Flex>
    </Flex>
  )
}

/** Every rule: what it checks, and (admins) on, off, or tuned. */
export function RulesTab() {
  const { hasRole } = useAuth()
  const admin = hasRole('admin')
  const { message } = App.useApp()
  const queryClient = useQueryClient()
  const rules = useQuery({ queryKey: ['advisor-rules'], queryFn: async () => unwrap(await api.GET('/api/advisor/rules')) })
  const environments = useQuery({ queryKey: ['environments'], queryFn: async () => unwrap(await api.GET('/api/environments')) })
  const toggle = useMutation({
    mutationFn: async (rule: AdvisorRule) =>
      unwrap(
        await api.PUT('/api/advisor/rules/{key}', {
          params: { path: { key: rule.key } },
          body: { enabled: !rule.enabled, off_in: rule.off_in, values: rule.values },
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['advisor-rules'] })
      void queryClient.invalidateQueries({ queryKey: ['findings'] })
      void queryClient.invalidateQueries({ queryKey: ['advisor-summary'] })
    },
    onError: (err) => void message.error(err.message),
  })
  const slugs = environments.data?.map((e) => e.slug) ?? []
  return (
    <Flex vertical gap={12}>
      {rules.isError && <Alert type="error" showIcon title={rules.error.message} />}
      <Table<AdvisorRule>
        rowKey="key"
        size="small"
        loading={rules.isPending}
        dataSource={rules.data ?? []}
        pagination={false}
        expandable={{
          expandedRowRender: (rule) =>
            admin ? <RuleEditor rule={rule} environments={slugs} /> : <Typography.Text>{rule.description}</Typography.Text>,
        }}
        columns={[
          { title: t('Kind'), dataIndex: 'category_title', width: 190 },
          {
            title: t('Rule'),
            key: 'title',
            render: (_, rule) => (
              <Flex vertical gap={2}>
                <span>{rule.title}</span>
                <Typography.Text type="secondary" style={{ fontSize: 12, fontFamily: 'monospace' }}>
                  {rule.key}
                </Typography.Text>
              </Flex>
            ),
          },
          {
            title: t('Off in'),
            dataIndex: 'off_in',
            width: 160,
            render: (v: string[]) => (v.length ? v.map((e) => <Tag key={e}>{e}</Tag>) : <Typography.Text type="secondary">–</Typography.Text>),
          },
          { title: t('Findings'), dataIndex: 'active', width: 100, align: 'right' },
          {
            title: t('On'),
            key: 'enabled',
            width: 80,
            render: (_, rule) => (
              <Switch
                checked={rule.enabled}
                disabled={!admin}
                loading={toggle.isPending && toggle.variables?.key === rule.key}
                aria-label={t('{title}: on', { title: rule.title })}
                onChange={() => toggle.mutate(rule)}
              />
            ),
          },
        ]}
      />
    </Flex>
  )
}
