import { Tag, Tooltip } from 'antd'
import { msg, t } from '../i18n'

// Category tags use neutral/brand colors only: red, orange and green are reserved for state.
const KIND: Record<string, { label: string; color?: string; help: string }> = {
  data_stream: { label: msg('data stream'), color: 'geekblue', help: msg('Append-only time series with rolling backing indices') },
  rollover: { label: 'rollover', color: 'purple', help: msg('Indices named base-000001 rolled over behind an alias') },
  alias: { label: 'alias', color: 'cyan', help: msg('Versioned indices (name-v1, -v2...) behind an alias') },
  template: { label: 'template', help: msg('Indices that share one index template') },
  dated: { label: msg('daily/dated'), help: msg('Indices with a date in their name, without a template') },
  standalone: { label: msg('single index'), help: msg('An index on its own') },
  system: { label: msg('system'), help: msg("Elastic's internal indices") },
}

const MODE: Record<string, { color?: string; help: string }> = {
  standard: { help: msg('Regular index') },
  logsdb: { color: 'blue', help: msg('Optimized for logs: sorted, compressed, up to ~65% smaller') },
  time_series: { color: 'purple', help: msg('Time series data stream (TSDS) for metrics; supports downsampling') },
  lookup: { color: 'cyan', help: msg('Small single-shard index for ES|QL LOOKUP JOIN') },
}

const CONTENT_HELP: Record<string, string> = {
  logs: msg('Timestamped log lines (has @timestamp and message or log.* fields)'),
  metrics: msg('Numeric measurements over time'),
  traces: msg('APM traces and spans'),
  events: msg('Timestamped events'),
  vector: msg('Holds vector fields for semantic or kNN search'),
  geo: msg('Mostly geographic data'),
  search: msg('Documents for full-text search (text fields, no time axis)'),
  entity: msg('Business records looked up by ID (keyword fields, no time axis)'),
  unknown: msg('No mapping yet (empty index)'),
}

export function KindTag({ kind }: { kind: string }) {
  const info = KIND[kind] ?? { label: kind, help: '' }
  return (
    <Tooltip title={info.help && t(info.help)}>
      <Tag color={info.color}>{t(info.label)}</Tag>
    </Tooltip>
  )
}

export function ModeTag({ mode }: { mode: string | null | undefined }) {
  if (!mode) return null
  const info = MODE[mode] ?? { help: '' }
  return (
    <Tooltip title={info.help && t(info.help)}>
      <Tag color={info.color}>{mode}</Tag>
    </Tooltip>
  )
}

export function ContentTag({ content }: { content: string | null | undefined }) {
  if (!content) return null
  return (
    <Tooltip title={CONTENT_HELP[content] && t(CONTENT_HELP[content])}>
      <Tag bordered={false}>{content}</Tag>
    </Tooltip>
  )
}

/** Where a field of an index came from, compared with the index template. */
export function OriginTag({ origin }: { origin: string | null | undefined }) {
  if (!origin) return null
  if (origin === 'template') return <Tag>{t('template')}</Tag>
  if (origin === 'elasticsearch') {
    return (
      <Tooltip title={t('Elasticsearch adds this field by itself (data streams and logsdb indices need it)')}>
        <Tag bordered={false}>{t('by Elasticsearch')}</Tag>
      </Tooltip>
    )
  }
  if (origin.startsWith('dynamic_template:')) {
    return (
      <Tooltip title={t('Created by the template\'s dynamic template "{name}"', { name: origin.slice('dynamic_template:'.length) })}>
        <Tag color="geekblue">{t('dynamic template')}</Tag>
      </Tooltip>
    )
  }
  // A state, not a category: the template does not define this field.
  return (
    <Tooltip title={t('Added by dynamic mapping when a document contained it: the template does not define it')}>
      <Tag color="warning">{t('dynamic')}</Tag>
    </Tooltip>
  )
}
