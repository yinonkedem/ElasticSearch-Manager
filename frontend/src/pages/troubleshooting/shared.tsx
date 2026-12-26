import { ThunderboltOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Button, Card, Flex, Tag, Tooltip, Typography } from 'antd'
import { Link } from 'react-router'

import { api, type TroubleFound, type TroubleReport, type TroubleTopic, unwrap } from '../../api/client'
import { CodeBlock } from '../../components/Markdown'
import { SeverityTag } from '../../components/StatusTags'
import { t } from '../../i18n'
import { ago } from '../../utils/format'
import { SCANS } from '../cluster/ScanBar'

/** What each topic finds now, from what the scans stored (the server asks no cluster for it). */
export function useTrouble() {
  return useQuery({
    queryKey: ['troubleshooting'],
    queryFn: async (): Promise<TroubleReport> => unwrap(await api.GET('/api/troubleshooting')),
    staleTime: 30_000,
  })
}

export function topicOf(report: TroubleReport | undefined, key: string): TroubleTopic | undefined {
  return report?.topics.find((topic) => topic.key === key)
}

const RANK: Record<string, number> = { critical: 0, warning: 1, info: 2 }

/** The worst severity of what a topic found. */
export function worst(found: TroubleFound[]): string | null {
  return found.reduce<string | null>((best, f) => (best === null || (RANK[f.severity] ?? 3) < (RANK[best] ?? 3) ? f.severity : best), null)
}

/** "Found on prod-a, test" with the worst severity's color. */
export function FoundTag({ found }: { found: TroubleFound[] }) {
  if (!found.length) return null
  const clusters = [...new Set(found.map((f) => f.cluster))]
  const severity = worst(found)
  return (
    <Tooltip title={found.map((f) => f.title).join('\n')}>
      <Tag color={severity === 'critical' ? 'error' : severity === 'warning' ? 'warning' : 'default'}>
        {t('Found on {clusters}', { clusters: clusters.join(', ') })}
      </Tag>
    </Tooltip>
  )
}

/** Which scan refreshes what a topic looks at: a button of the cluster page, or the 5-minute health check. */
export function scanLabel(scan: string): string {
  const found = SCANS.find((s) => s.kind === scan)
  return found ? t(found.label) : scan
}

/** The automation page for this fix, with the cluster and the fields filled in. */
export function applyLink(found: TroubleFound): string | null {
  if (!found.apply) return null
  const query = new URLSearchParams({ cluster: String(found.cluster_id) })
  for (const [key, value] of Object.entries(found.apply.values)) query.set(`v.${key}`, value)
  return `/admin/automations/${found.apply.automation}?${query.toString()}`
}

/** The first commands on the server of a node that left (the portal has no SSH: they are copied and run there). */
export function serverSteps(found: TroubleFound): string | null {
  if (!found.server) return null
  return [
    'systemctl status elasticsearch --no-pager',
    'journalctl -u elasticsearch -n 200 --no-pager',
    'df -h /var/lib/elasticsearch /var/log/elasticsearch',
    "dmesg -T | grep -i -E 'killed process|out of memory' | tail -5",
    'systemctl start elasticsearch',
  ].join('\n')
}

/** One problem found on one cluster: what, where, as of which scan, the commands, and the fix to apply. */
export function FoundCard({ found }: { found: TroubleFound }) {
  const link = applyLink(found)
  const server = serverSteps(found)
  const where = found.server?.host ?? found.server?.ip ?? found.server?.node
  return (
    <Card size="small">
      <Flex vertical gap={8}>
        <Flex gap={8} align="center" wrap>
          <SeverityTag severity={found.severity} />
          <Link to={`/clusters/${found.cluster_id}`}>{found.cluster}</Link>
          <Typography.Text type="secondary">{found.environment}</Typography.Text>
        </Flex>
        <Typography.Text strong dir="auto">
          {found.title}
        </Typography.Text>
        <Typography.Text dir="auto">{found.detail}</Typography.Text>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {found.scanned_at
            ? t('From the {scan} scan, {when}: scan the cluster again for its state now.', { scan: scanLabel(found.scan), when: ago(found.scanned_at) })
            : t('From the last scans: scan the cluster for its state now.')}
        </Typography.Text>
        {server && (
          <>
            <Typography.Text>
              {found.server?.ip && where !== found.server.ip
                ? t('On the server {server} ({ip}), as root:', { server: where ?? '', ip: found.server.ip })
                : t('On the server {server}, as root:', { server: where ?? '' })}
            </Typography.Text>
            <CodeBlock lang="bash" text={server} />
          </>
        )}
        {found.fix && (
          <>
            <Typography.Text>{t('In Kibana Dev Tools:')}</Typography.Text>
            <CodeBlock lang="" text={found.fix} />
          </>
        )}
        {found.fix_note && (
          <Typography.Text type="secondary" dir="auto">
            {found.fix_note}
          </Typography.Text>
        )}
        {link && found.apply && (
          <Flex gap={8} align="center" wrap>
            <Link to={link}>
              <Button type="primary" icon={<ThunderboltOutlined />}>
                {t('Apply: {automation}', { automation: found.apply.name })}
              </Button>
            </Link>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {t('A dry run first, then an admin account you type for this run only.')}
            </Typography.Text>
          </Flex>
        )}
      </Flex>
    </Card>
  )
}
