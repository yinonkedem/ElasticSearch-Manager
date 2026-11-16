import { Tag, Tooltip } from 'antd'

// Category tags use neutral/brand colors only: red, orange and green are reserved for state.
const KIND: Record<string, { label: string; color?: string; help: string }> = {
  data_stream: { label: 'data stream', color: 'geekblue', help: 'Append-only time series with rolling backing indices' },
  rollover: { label: 'rollover', color: 'purple', help: 'Indices named base-000001 rolled over behind an alias' },
  alias: { label: 'alias', color: 'cyan', help: 'Versioned indices (name-v1, -v2...) behind an alias' },
  template: { label: 'template', help: 'Indices that share one index template' },
  dated: { label: 'daily/dated', help: 'Indices with a date in their name, without a template' },
  standalone: { label: 'single index', help: 'An index on its own' },
  system: { label: 'system', help: "Elastic's internal indices" },
}

const MODE: Record<string, { color?: string; help: string }> = {
  standard: { help: 'Regular index' },
  logsdb: { color: 'blue', help: 'Optimized for logs: sorted, compressed, up to ~65% smaller' },
  time_series: { color: 'purple', help: 'Time series data stream (TSDS) for metrics; supports downsampling' },
  lookup: { color: 'cyan', help: 'Small single-shard index for ES|QL LOOKUP JOIN' },
}

const CONTENT_HELP: Record<string, string> = {
  logs: 'Timestamped log lines (has @timestamp and message or log.* fields)',
  metrics: 'Numeric measurements over time',
  traces: 'APM traces and spans',
  events: 'Timestamped events',
  vector: 'Holds vector fields for semantic or kNN search',
  geo: 'Mostly geographic data',
  search: 'Documents for full-text search (text fields, no time axis)',
  entity: 'Business records looked up by ID (keyword fields, no time axis)',
  unknown: 'No mapping yet (empty index)',
}

export function KindTag({ kind }: { kind: string }) {
  const info = KIND[kind] ?? { label: kind, help: '' }
  return (
    <Tooltip title={info.help}>
      <Tag color={info.color}>{info.label}</Tag>
    </Tooltip>
  )
}

export function ModeTag({ mode }: { mode: string | null | undefined }) {
  if (!mode) return null
  const info = MODE[mode] ?? { help: '' }
  return (
    <Tooltip title={info.help}>
      <Tag color={info.color}>{mode}</Tag>
    </Tooltip>
  )
}

export function ContentTag({ content }: { content: string | null | undefined }) {
  if (!content) return null
  return (
    <Tooltip title={CONTENT_HELP[content]}>
      <Tag bordered={false}>{content}</Tag>
    </Tooltip>
  )
}

/** Where a field of an index came from, compared with the index template. */
export function OriginTag({ origin }: { origin: string | null | undefined }) {
  if (!origin) return null
  if (origin === 'template') return <Tag>template</Tag>
  if (origin === 'elasticsearch') {
    return (
      <Tooltip title="Elasticsearch adds this field by itself (data streams and logsdb indices need it)">
        <Tag bordered={false}>by Elasticsearch</Tag>
      </Tooltip>
    )
  }
  if (origin.startsWith('dynamic_template:')) {
    return (
      <Tooltip title={`Created by the template's dynamic template "${origin.slice('dynamic_template:'.length)}"`}>
        <Tag color="geekblue">dynamic template</Tag>
      </Tooltip>
    )
  }
  // A state, not a category: the template does not define this field.
  return (
    <Tooltip title="Added by dynamic mapping when a document contained it: the template does not define it">
      <Tag color="warning">dynamic</Tag>
    </Tooltip>
  )
}
