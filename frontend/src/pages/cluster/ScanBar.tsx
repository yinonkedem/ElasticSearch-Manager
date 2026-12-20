import { ReloadOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { App, Button, Card, Flex, Tooltip, Typography } from 'antd'
import { useEffect, useRef } from 'react'

import { api, type ClusterScan, unwrap } from '../../api/client'
import { msg, t } from '../../i18n'
import { ago } from '../../utils/format'

export type ScanKind = 'health' | 'nodes' | 'indices' | 'objects' | 'security' | 'components' | 'usage' | 'audit'

/** Each scan button, what it reads, in the order shown. */
export const SCANS: { kind: ScanKind; label: string; reads: string }[] = [
  { kind: 'health', label: msg('Health'), reads: msg('Cluster health, and why shards are not assigned') },
  { kind: 'nodes', label: msg('Nodes'), reads: msg('Nodes and their servers: versions, OS, disk, memory, CPU') },
  { kind: 'indices', label: msg('Indices'), reads: msg('Indices, data streams, mappings, settings, lifecycle') },
  { kind: 'objects', label: msg('Templates and settings'), reads: msg('Templates, ILM and snapshot policies, ingest pipelines, cluster settings') },
  { kind: 'security', label: msg('Security'), reads: msg('Users, roles, role mappings, API keys') },
  { kind: 'components', label: msg('Components'), reads: msg('Logstash, Beats, Kibana, LLMs and models that work with the cluster') },
  { kind: 'usage', label: msg('Field usage'), reads: msg('Which fields searches use: the heaviest scan') },
  { kind: 'audit', label: msg('Audit logs'), reads: msg('What is new in the security audit logs stored on this cluster') },
]
/** What Scan everything reads (the server's default): all but field usage and the audit logs. */
export const EVERYTHING: ScanKind[] = ['health', 'nodes', 'indices', 'objects', 'security', 'components']
const OPEN = new Set(['requested', 'running'])
/** Scans an older Elasticsearch cannot answer: the version that has what they read. */
const NEEDS: Partial<Record<ScanKind, [number, number]>> = { usage: [7, 15] }

/** Whether a cluster's version ("7.5.2") is at least major.minor; an unknown version is taken as recent. */
export function atLeast(version: string | null | undefined, [major, minor]: [number, number]): boolean {
  const match = /^(\d+)\.(\d+)/.exec(version ?? '')
  if (!match) return true
  const [found, foundMinor] = [Number(match[1]), Number(match[2])]
  return found > major || (found === major && foundMinor >= minor)
}

function kindsOf(scan: ClusterScan): string[] {
  return scan.kinds.length ? scan.kinds : EVERYTHING
}

/** The cluster's scan under way (or the last one), shared by every scan button of the cluster's page. Only one
 * of them (the scan bar) says when a scan ends: `announce`. */
export function useClusterScan(clusterId: number, announce = false) {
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
      // Fresh data: every part of the cluster's page.
      void queryClient.invalidateQueries({ predicate: (q) => q.queryKey[1] === clusterId })
      if (announce && status === 'failed') void message.warning(t('The scan failed: {error}', { error: scan?.error ?? '' }))
      else if (announce && scan?.error) void message.warning(t('Scan finished: {error}', { error: scan.error }))
      else if (announce) void message.success(t('Scan finished: the page shows the cluster as it is now.'))
    }
    previous.current = status
  }, [scan?.status, scan?.error, clusterId, queryClient, message, announce])
  const start = useMutation({
    mutationFn: async (kinds: ScanKind[]) =>
      unwrap(await api.POST('/api/clusters/{cluster_id}/scans', { params: { path: { cluster_id: clusterId } }, body: { kinds } })),
    onSuccess: (started) => {
      previous.current = started.status
      queryClient.setQueryData(['cluster-scan', clusterId], started)
    },
    onError: (error) => void message.error(error.message),
  })
  return { scan, open, start: (kinds: ScanKind[]) => start.mutate(kinds), starting: start.isPending }
}

/** One button per part of the cluster, and Scan everything: on demand, the portal reads a cluster only then. */
export function ScanBar({ clusterId, collection, version }: { clusterId: number; collection: 'on_demand' | 'automatic'; version?: string | null }) {
  const { scan, open, start, starting } = useClusterScan(clusterId, true)
  const recent = useQuery({
    queryKey: ['cluster-scans', clusterId],
    queryFn: async (): Promise<ClusterScan[]> =>
      unwrap(await api.GET('/api/clusters/{cluster_id}/scans', { params: { path: { cluster_id: clusterId } } })),
  })
  const running = open && scan ? kindsOf(scan) : []
  const last = (kind: ScanKind) => (recent.data ?? []).find((s) => s.status === 'done' && kindsOf(s).includes(kind))
  const button = (kind: ScanKind, label: string, reads: string) => {
    const done = last(kind)
    const needs = NEEDS[kind]
    if (needs && !atLeast(version, needs)) {
      return (
        <Tooltip key={kind} title={t('Needs Elasticsearch {version} or newer; this cluster has {found}.', { version: needs.join('.'), found: version ?? '?' })}>
          <Button size="small" disabled>
            {t(label)}
          </Button>
        </Tooltip>
      )
    }
    return (
      <Tooltip
        key={kind}
        title={
          <>
            {t(reads)}
            <br />
            {done ? t('Last scanned {when} by {user}', { when: ago(done.finished_at), user: done.requested_by ?? '–' }) : t('Not scanned yet')}
          </>
        }
      >
        <Button size="small" loading={running.includes(kind)} disabled={(open || starting) && !running.includes(kind)} onClick={() => start([kind])}>
          {t(label)}
        </Button>
      </Tooltip>
    )
  }
  return (
    <Card size="small" style={{ marginBottom: 12 }} data-tour="cluster-scans">
      <Flex vertical gap={8}>
        <Flex wrap gap={6} align="center">
          <Typography.Text strong style={{ marginInlineEnd: 4 }}>
            {t('Scan')}
          </Typography.Text>
          {SCANS.map(({ kind, label, reads }) => button(kind, label, reads))}
          <Tooltip title={t('Health, nodes, indices, templates and settings, security and components, one after another')}>
            <Button type="primary" size="small" icon={<ReloadOutlined />} disabled={open || starting} onClick={() => start(EVERYTHING)}>
              {t('Scan everything')}
            </Button>
          </Tooltip>
        </Flex>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {open
            ? t('Scanning, one part after another…')
            : collection === 'on_demand'
              ? t('The portal reads this cluster only when you scan it, so the page shows it as it was then. Only its health is checked by itself, every 5 minutes.')
              : t('The portal reads this cluster by itself; a scan reads a part now.')}
        </Typography.Text>
      </Flex>
    </Card>
  )
}
