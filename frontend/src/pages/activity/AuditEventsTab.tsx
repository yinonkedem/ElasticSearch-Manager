import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { Alert, Button, Descriptions, Flex, Input, Select, Table, Tag, Tooltip, Typography } from 'antd'
import { useState } from 'react'

import { type AuditEvent, api, unwrap } from '../../api/client'
import { type RangeName, RangeSelect } from '../../components/TimeSeriesChart'
import { ago, dateTime } from '../../utils/format'
import { KindTag, PrincipalLabel } from './AuditTags'

type Kind = 'security' | 'admin' | 'denied' | 'failed' | 'run_as'

const KINDS: { value: Kind; label: string }[] = [
  { value: 'security', label: 'Security changes (users, roles, API keys)' },
  { value: 'admin', label: 'Admin changes (indices, templates, policies, settings)' },
  { value: 'denied', label: 'Refused requests' },
  { value: 'failed', label: 'Failed sign-ins' },
  { value: 'run_as', label: 'Run as another user' },
]

function Details({ event }: { event: AuditEvent }) {
  return (
    <Descriptions size="small" column={2} bordered>
      <Descriptions.Item label="Action">
        <Typography.Text code>{event.action ?? event.event_action}</Typography.Text>
      </Descriptions.Item>
      <Descriptions.Item label="Outcome">{event.event_action}</Descriptions.Item>
      {event.indices.length > 0 && (
        <Descriptions.Item label="Indices" span={2}>
          {event.indices.join(', ')}
        </Descriptions.Item>
      )}
      {(event.principal.roles as string[] | undefined)?.length ? (
        <Descriptions.Item label="Roles" span={2}>
          {(event.principal.roles as string[]).join(', ')}
        </Descriptions.Item>
      ) : null}
      {event.run_by && <Descriptions.Item label="Signed in as">{event.run_by}</Descriptions.Item>}
      {event.url_path && (
        <Descriptions.Item label="Request">
          {event.method} {event.url_path}
        </Descriptions.Item>
      )}
      {event.opaque_id && <Descriptions.Item label="X-Opaque-Id">{event.opaque_id}</Descriptions.Item>}
      {event.request_id && <Descriptions.Item label="Request id">{event.request_id}</Descriptions.Item>}
      {event.change && (
        <Descriptions.Item label="Change" span={2}>
          <pre style={{ margin: 0, fontSize: 12, whiteSpace: 'pre-wrap' }}>
            {JSON.stringify((event.change as { details?: unknown }).details ?? event.change, null, 2)}
          </pre>
        </Descriptions.Item>
      )}
    </Descriptions>
  )
}

/** Security changes, admin changes, refused requests and failed sign-ins, one by one, newest first. */
export function AuditEventsTab({ onPrincipal }: { onPrincipal: (key: string) => void }) {
  const [range, setRange] = useState<RangeName>('7d')
  const [kind, setKind] = useState<Kind>()
  const [clusterId, setClusterId] = useState<number>()
  const [text, setText] = useState<string>()
  const fleet = useQuery({ queryKey: ['fleet'], queryFn: async () => unwrap(await api.GET('/api/fleet')) })
  const events = useInfiniteQuery({
    queryKey: ['audit-events', range, kind, clusterId, text],
    queryFn: async ({ pageParam }) =>
      unwrap(
        await api.GET('/api/audit/events', {
          params: { query: { range, kind, cluster_id: clusterId, q: text, cursor: pageParam ?? undefined, limit: 50 } },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next ?? null,
    refetchInterval: 60_000,
  })
  const first = events.data?.pages[0]
  const rows = events.data?.pages.flatMap((page) => page.events ?? []) ?? []

  return (
    <Flex vertical gap={12}>
      <Flex gap={8} wrap align="center">
        <RangeSelect value={range} onChange={setRange} />
        <Select
          allowClear
          placeholder="What"
          style={{ width: 330 }}
          aria-label="What"
          options={KINDS}
          onChange={(value?: Kind) => setKind(value)}
        />
        <Select
          allowClear
          placeholder="Cluster"
          style={{ width: 180 }}
          aria-label="Cluster"
          options={fleet.data?.flatMap((env) => env.clusters.map((c) => ({ value: c.id, label: c.name })))}
          onChange={(value?: number) => setClusterId(value)}
        />
        <Input.Search
          allowClear
          placeholder="Search, e.g. an index or a user"
          style={{ width: 280 }}
          onSearch={(value) => setText(value || undefined)}
        />
      </Flex>
      {events.isError && <Alert type="error" showIcon title={events.error.message} />}
      {first && !first.configured && (
        <Alert type="info" showIcon title="Set up the telemetry store (Admin → Telemetry store): audit events are kept there." />
      )}
      {first?.error && <Alert type="error" showIcon title={first.error} />}
      <Table<AuditEvent>
        rowKey="id"
        size="middle"
        loading={events.isPending}
        dataSource={rows}
        pagination={false}
        scroll={{ x: 900 }}
        locale={{ emptyText: 'Nothing in this time.' }}
        expandable={{ expandedRowRender: (event) => <Details event={event} /> }}
        columns={[
          {
            title: 'When',
            dataIndex: 'ts',
            width: 110,
            render: (ts: string) => <Tooltip title={dateTime(ts)}>{ago(ts)}</Tooltip>,
          },
          { title: 'What', dataIndex: 'kind', width: 160, render: (k: string) => <KindTag kind={k} /> },
          {
            title: 'Event',
            key: 'summary',
            render: (_, event) => (
              <Flex vertical gap={2}>
                <Typography.Text>{event.summary}</Typography.Text>
                {event.automatic && (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    done by Elasticsearch itself, with this account's permissions
                  </Typography.Text>
                )}
              </Flex>
            ),
          },
          {
            title: 'Who',
            key: 'who',
            width: 200,
            render: (_, event) => (
              <PrincipalLabel
                name={String(event.principal.name ?? '?')}
                type={event.principal.type as string | undefined}
                owner={event.principal.owner as string | undefined}
                onOpen={event.principal.key ? () => onPrincipal(String(event.principal.key)) : undefined}
              />
            ),
          },
          {
            title: 'Cluster',
            key: 'cluster',
            width: 160,
            render: (_, event) => (
              <Flex gap={6} align="center">
                {event.environment && <Tag>{event.environment}</Tag>}
                {event.cluster}
              </Flex>
            ),
          },
          {
            title: 'From',
            key: 'from',
            width: 130,
            render: (_, event) => (event.origin.ip as string | undefined) ?? '–',
          },
        ]}
      />
      {events.hasNextPage && (
        <Button onClick={() => void events.fetchNextPage()} loading={events.isFetchingNextPage}>
          Load older events
        </Button>
      )}
    </Flex>
  )
}
