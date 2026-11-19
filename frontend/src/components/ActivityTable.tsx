import { useInfiniteQuery } from '@tanstack/react-query'
import { Alert, Button, Flex, Table, Tag, Tooltip, Typography } from 'antd'
import { useState } from 'react'

import { api, type ChangeEvent, unwrap } from '../api/client'
import { ActorCell } from '../pages/activity/AuditTags'
import { PrincipalDrawer } from '../pages/activity/PrincipalDrawer'
import { ago, dateTime } from '../utils/format'
import { SeverityTag } from './StatusTags'
import { t } from '../i18n'

export interface ActivityFilters {
  cluster_id?: number
  environment?: string
  severity?: 'info' | 'warning' | 'critical'
  kind?: string
  q?: string
  who?: string
}

/** The change timeline, newest first, 100 at a time, with who made each change (from the audit logs).
 * Clicking who opens their activity; pages that show it themselves pass `onPrincipal`. */
export function ActivityTable({
  filters,
  showCluster = true,
  onPrincipal,
}: {
  filters: ActivityFilters
  showCluster?: boolean
  onPrincipal?: (key: string) => void
}) {
  const [principal, setPrincipal] = useState<string | null>(null)
  const open = onPrincipal ?? setPrincipal
  const events = useInfiniteQuery({
    queryKey: ['activity', filters],
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET('/api/activity', {
          params: { query: { ...filters, before: pageParam ?? undefined, limit: 100 } },
        }),
      ),
    initialPageParam: null as number | null,
    getNextPageParam: (last) => last.next_before ?? null,
    refetchInterval: 30_000,
  })
  const rows: ChangeEvent[] = events.data?.pages.flatMap((page) => page.events) ?? []

  return (
    <Flex vertical gap={12}>
      {events.isError && <Alert type="error" showIcon title={events.error.message} />}
      <Table<ChangeEvent>
        rowKey="id"
        size="middle"
        loading={events.isPending}
        dataSource={rows}
        pagination={false}
        locale={{ emptyText: t('No changes recorded yet. Changes appear here as the clusters are collected.') }}
        expandable={{
          rowExpandable: (row) => Object.keys(row.details ?? {}).length > 0,
          expandedRowRender: (row) => (
            <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap' }}>{JSON.stringify(row.details, null, 2)}</pre>
          ),
        }}
        columns={[
          {
            title: t('When'),
            dataIndex: 'ts',
            width: 120,
            render: (ts: string) => <Tooltip title={dateTime(ts)}>{ago(ts)}</Tooltip>,
          },
          { title: t('Severity'), dataIndex: 'severity', width: 120, render: (s: string) => <SeverityTag severity={s} /> },
          ...(showCluster
            ? [
                {
                  title: t('Cluster'),
                  key: 'cluster',
                  width: 170,
                  render: (_: unknown, row: ChangeEvent) => (
                    <Flex gap={6} align="center">
                      <Tag>{row.environment}</Tag>
                      {row.cluster}
                    </Flex>
                  ),
                },
              ]
            : []),
          {
            title: t('Change'),
            key: 'change',
            render: (_: unknown, row: ChangeEvent) => (
              <Flex vertical gap={2}>
                <Typography.Text>{row.summary}</Typography.Text>
                <Typography.Text type="secondary" style={{ fontSize: 12, fontFamily: 'monospace' }}>
                  {row.kind}
                </Typography.Text>
              </Flex>
            ),
          },
          {
            title: t('By'),
            key: 'actor',
            width: 220,
            render: (_: unknown, row: ChangeEvent) => <ActorCell actor={row.actor} onOpen={open} />,
          },
        ]}
      />
      {events.hasNextPage && (
        <Button onClick={() => void events.fetchNextPage()} loading={events.isFetchingNextPage}>{t('Load older changes')}</Button>
      )}
      {!onPrincipal && <PrincipalDrawer principalKey={principal} onClose={() => setPrincipal(null)} />}
    </Flex>
  )
}
