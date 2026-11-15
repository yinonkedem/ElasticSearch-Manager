import { useInfiniteQuery } from '@tanstack/react-query'
import { Alert, Button, Flex, Table, Tag, Tooltip, Typography } from 'antd'

import { api, type ChangeEvent, unwrap } from '../api/client'
import { ago, dateTime } from '../utils/format'
import { SeverityTag } from './StatusTags'

export interface ActivityFilters {
  cluster_id?: number
  environment?: string
  severity?: 'info' | 'warning' | 'critical'
  kind?: string
  q?: string
}

/** The change timeline, newest first, 100 at a time. */
export function ActivityTable({ filters, showCluster = true }: { filters: ActivityFilters; showCluster?: boolean }) {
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
        locale={{ emptyText: 'No changes recorded yet. Changes appear here as the clusters are collected.' }}
        expandable={{
          rowExpandable: (row) => Object.keys(row.details ?? {}).length > 0,
          expandedRowRender: (row) => (
            <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap' }}>{JSON.stringify(row.details, null, 2)}</pre>
          ),
        }}
        columns={[
          {
            title: 'When',
            dataIndex: 'ts',
            width: 120,
            render: (ts: string) => <Tooltip title={dateTime(ts)}>{ago(ts)}</Tooltip>,
          },
          { title: 'Severity', dataIndex: 'severity', width: 120, render: (s: string) => <SeverityTag severity={s} /> },
          ...(showCluster
            ? [
                {
                  title: 'Cluster',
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
            title: 'Change',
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
        ]}
      />
      {events.hasNextPage && (
        <Button onClick={() => void events.fetchNextPage()} loading={events.isFetchingNextPage}>
          Load older changes
        </Button>
      )}
    </Flex>
  )
}
