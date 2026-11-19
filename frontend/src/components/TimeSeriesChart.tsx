import { Card, Empty, Segmented, Table, Typography } from 'antd'
import { LineChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { type ReactNode, useEffect, useMemo, useRef, useState } from 'react'

import { isRtl, t } from '../i18n'
import { INK, SERIES } from '../theme/viz'
import { dateTime } from '../utils/format'

echarts.use([LineChart, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer])

const SPARSE_POINTS = 40

/** Fill a single missing sample between two known ones (a late collection); longer gaps stay visible. */
export function bridgeShortGaps(values: (number | null)[]): (number | null)[] {
  return values.map((value, i) => {
    if (value != null || i === 0 || i === values.length - 1) return value
    const before = values[i - 1]
    const after = values[i + 1]
    return before != null && after != null ? (before + after) / 2 : null
  })
}

export interface ChartSeries {
  name: string
  values: (number | null)[]
}

interface ChartProps {
  timestamps: number[]
  series: ChartSeries[]
  format: (value: number) => string
  area?: boolean
  yMax?: number
  height?: number
}

/** Line chart for one measure (one unit, one axis). Crosshair + one tooltip listing every series. */
export function TimeSeriesChart({ timestamps, series, format, area = false, yMax, height = 200 }: ChartProps) {
  const element = useRef<HTMLDivElement>(null)
  const chart = useRef<echarts.ECharts | null>(null)

  useEffect(() => {
    if (!element.current) return
    chart.current = echarts.init(element.current, undefined, { renderer: 'canvas' })
    const observer = new ResizeObserver(() => chart.current?.resize())
    observer.observe(element.current)
    return () => {
      observer.disconnect()
      chart.current?.dispose()
      chart.current = null
    }
  }, [])

  useEffect(() => {
    const multi = series.length > 1
    const bridged = series.map((s) => bridgeShortGaps(s.values))
    chart.current?.setOption(
      {
        animation: false,
        grid: { left: 8, right: 16, top: multi ? 28 : 12, bottom: 4, containLabel: true },
        legend: multi
          ? {
              top: 0,
              left: 0,
              icon: 'roundRect',
              itemWidth: 14,
              itemHeight: 2,
              itemStyle: { borderWidth: 0 },
              textStyle: { color: INK.secondary },
            }
          : { show: false },
        tooltip: {
          trigger: 'axis',
          backgroundColor: INK.tooltip,
          borderColor: INK.baseline,
          textStyle: { color: INK.primary },
          axisPointer: { type: 'line', lineStyle: { color: INK.baseline, width: 1 } },
          formatter: (params: unknown) => {
            const rows = params as { seriesName: string; color: string; value: [number, number | null] }[]
            if (!rows.length) return ''
            const time = echarts.format.encodeHTML(dateTime(rows[0]!.value[0]))
            const lines = rows.map(
              (row) =>
                `<div style="display:flex;align-items:center;gap:8px">` +
                `<span style="width:12px;height:2px;background:${row.color}"></span>` +
                `<b>${row.value[1] == null ? '–' : echarts.format.encodeHTML(format(row.value[1]))}</b>` +
                `<span style="color:${INK.secondary}">${echarts.format.encodeHTML(row.seriesName)}</span></div>`,
            )
            const dir = isRtl() ? 'rtl' : 'ltr'
            return `<div dir="${dir}"><div style="color:${INK.muted};margin-bottom:4px">${time}</div>${lines.join('')}</div>`
          },
        },
        xAxis: {
          type: 'time',
          axisLine: { lineStyle: { color: INK.baseline } },
          axisTick: { show: false },
          axisLabel: { color: INK.muted, hideOverlap: true },
          splitLine: { show: false },
        },
        yAxis: {
          type: 'value',
          max: yMax,
          axisLabel: { color: INK.muted, formatter: (v: number) => format(v) },
          splitLine: { lineStyle: { color: INK.grid, width: 1, type: 'solid' } },
        },
        series: series.map((s, i) => ({
          type: 'line',
          name: s.name,
          data: timestamps.map((time, j) => [time, bridged[i]?.[j] ?? null]),
          // While history is short, isolated points have no neighbors to draw a line to: show them as dots
          // (8px, with a 2px ring in the surface color so they stay readable where lines cross).
          showSymbol: s.values.filter((v) => v != null).length < SPARSE_POINTS,
          symbol: 'circle',
          symbolSize: 8,
          connectNulls: false,
          lineStyle: { width: 2, color: SERIES[i % SERIES.length], cap: 'round', join: 'round' },
          itemStyle: { color: SERIES[i % SERIES.length], borderColor: INK.surface, borderWidth: 2 },
          areaStyle: area && !multi ? { color: SERIES[0], opacity: 0.1 } : undefined,
          emphasis: { disabled: true },
        })),
      },
      true,
    )
  }, [timestamps, series, format, area, yMax])

  // Time runs left to right in both languages (as in Hebrew charts); the texts in it follow the language.
  return <div ref={element} dir="ltr" style={{ width: '100%', height }} />
}

export interface SeriesResponse {
  configured: boolean
  error?: string
  interval?: string
  timestamps?: number[]
  series?: Record<string, (number | null)[]>
}

interface CardProps {
  title: ReactNode
  data: SeriesResponse | undefined
  fetching?: boolean
  lines: { field: string; name: string }[]
  format: (value: number) => string
  area?: boolean
  yMax?: number
}

/** A chart in a card, with a table view of the same numbers (nothing is readable only by hovering). */
export function ChartCard({ title, data, fetching, lines, format, area, yMax }: CardProps) {
  const [view, setView] = useState<'chart' | 'table'>('chart')
  const timestamps = useMemo(() => data?.timestamps ?? [], [data])
  const series = useMemo(
    () => lines.map((line) => ({ name: line.name, values: data?.series?.[line.field] ?? [] })),
    [data, lines],
  )
  const hasPoints = series.some((s) => s.values.some((v) => v != null))

  let body: ReactNode
  if (data && !data.configured) {
    body = <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('Configure the telemetry store (Admin) to see history')} />
  } else if (data?.error) {
    body = <Typography.Text type="danger">{data.error}</Typography.Text>
  } else if (data && !hasPoints) {
    body = <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('Collecting… the first points appear within minutes')} />
  } else if (view === 'table') {
    const rows = timestamps
      .map((time, i) => ({ key: time, time, values: series.map((s) => s.values[i] ?? null) }))
      .filter((row) => row.values.some((v) => v != null))
      .reverse()
    body = (
      <Table
        size="small"
        rowKey="key"
        dataSource={rows}
        pagination={{ pageSize: 8, size: 'small' }}
        columns={[
          { title: t('Time'), dataIndex: 'time', render: (time: number) => dateTime(time) },
          ...series.map((s, i) => ({
            title: s.name,
            key: s.name,
            align: 'right' as const,
            render: (_: unknown, row: { values: (number | null)[] }) =>
              row.values[i] == null ? '–' : format(row.values[i] as number),
          })),
        ]}
      />
    )
  } else {
    body = <TimeSeriesChart timestamps={timestamps} series={series} format={format} area={area} yMax={yMax} />
  }

  return (
    <Card
      size="small"
      title={title}
      extra={
        <Segmented
          size="small"
          value={view}
          onChange={(v) => setView(v as 'chart' | 'table')}
          options={[
            { label: t('Chart'), value: 'chart' },
            { label: t('Table'), value: 'table' },
          ]}
        />
      }
      // Refetch keeps the frame: the previous chart stays, slightly faded, while new data loads.
      styles={{ body: { opacity: fetching ? 0.55 : 1, transition: 'opacity 0.2s' } }}
    >
      {body}
    </Card>
  )
}

export const RANGES = ['1h', '6h', '24h', '7d', '30d'] as const
export type RangeName = (typeof RANGES)[number]

export function RangeSelect({ value, onChange }: { value: RangeName; onChange: (value: RangeName) => void }) {
  return (
    <Segmented
      value={value}
      onChange={(v) => onChange(v as RangeName)}
      options={RANGES.map((r) => ({ label: t('Last {r}', { r }), value: r }))}
    />
  )
}
