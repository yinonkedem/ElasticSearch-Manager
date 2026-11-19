import { WarningFilled } from '@ant-design/icons'
import { Flex, Tooltip, Typography } from 'antd'

import { SERIES, STATUS } from '../theme/viz'
import { pct } from '../utils/format'
import { t } from '../i18n'

interface Props {
  label: string
  value: number | null | undefined
  /** At or above this the meter turns to warning (with an icon, not color alone). */
  warn: number
  critical: number
  hint?: string
}

/** A single ratio against a limit, e.g. the fullest node's disk against Elasticsearch's watermarks. */
export function Meter({ label, value, warn, critical, hint }: Props) {
  const level = value == null ? 'none' : value >= critical ? 'critical' : value >= warn ? 'warning' : 'normal'
  const fill = level === 'critical' ? STATUS.critical : level === 'warning' ? STATUS.warning : SERIES[0]
  const width = Math.min(100, Math.max(0, value ?? 0))
  return (
    <Tooltip title={hint}>
      <div style={{ minWidth: 0 }}>
        <Flex justify="space-between" align="baseline">
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {label}
          </Typography.Text>
          <Typography.Text style={{ fontSize: 12, fontWeight: 600, whiteSpace: 'nowrap' }}>
            {(level === 'warning' || level === 'critical') && (
              <WarningFilled style={{ color: fill, marginInlineEnd: 4 }} aria-label={level} />
            )}
            {pct(value)}
          </Typography.Text>
        </Flex>
        {/* The track is a light step of the fill's own color, so the state reads across the whole bar. */}
        <div
          role="meter"
          aria-label={label}
          aria-valuenow={value ?? undefined}
          aria-valuemin={0}
          aria-valuemax={100}
          style={{ height: 6, borderRadius: 3, background: `${fill}33`, marginTop: 4 }}
        >
          <div style={{ width: `${width}%`, height: '100%', borderRadius: 3, background: fill }} />
        </div>
      </div>
    </Tooltip>
  )
}

/** Elasticsearch's default disk watermarks: 85% (low) and 90% (high). */
export function DiskMeter({ value }: { value: number | null | undefined }) {
  return (
    <Meter
      label={t('Disk (fullest node)')}
      value={value}
      warn={85}
      critical={90}
      hint={t('Above 85% Elasticsearch stops placing new shards on the node; above 90% it moves shards away.')}
    />
  )
}

export function HeapMeter({ value }: { value: number | null | undefined }) {
  return (
    <Meter
      label={t('Heap (highest node)')}
      value={value}
      warn={75}
      critical={85}
      hint={t('Sustained heap use above 75% leads to long garbage collection pauses.')}
    />
  )
}
