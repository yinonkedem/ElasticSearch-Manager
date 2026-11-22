import { BarChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import * as echarts from 'echarts/core'
import { CanvasRenderer } from 'echarts/renderers'
import { useEffect, useRef } from 'react'

import { isRtl } from '../i18n'
import { INK } from '../theme/viz'

echarts.use([BarChart, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer])

export interface BarSeries {
  name: string
  values: number[]
  color: string
}

interface Props {
  labels: string[]
  series: BarSeries[]
  /** Periods still in progress (or partial): drawn faded. */
  faded?: boolean[]
  format: (value: number) => string
  ariaLabel: string
  height?: number
}

/** Bars per period (month or year), stacked when there is more than one series. */
export function PeriodBarChart({ labels, series, faded = [], format, ariaLabel, height = 260 }: Props) {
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
    const stacked = series.length > 1
    chart.current?.setOption(
      {
        animation: false,
        grid: { left: 8, right: 16, top: stacked ? 28 : 12, bottom: 4, containLabel: true },
        legend: stacked
          ? { top: 0, left: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 10, textStyle: { color: INK.secondary } }
          : { show: false },
        tooltip: {
          trigger: 'axis',
          axisPointer: { type: 'shadow' },
          backgroundColor: INK.tooltip,
          borderColor: INK.grid,
          textStyle: { color: INK.primary },
          valueFormatter: (value: unknown) => format(Number(value)),
          extraCssText: `direction:${isRtl() ? 'rtl' : 'ltr'}`,
        },
        xAxis: {
          type: 'category',
          data: labels,
          axisLine: { lineStyle: { color: INK.baseline } },
          axisTick: { show: false },
          axisLabel: { color: INK.secondary },
        },
        yAxis: {
          type: 'value',
          splitLine: { lineStyle: { color: INK.grid } },
          axisLabel: { color: INK.secondary, formatter: (value: number) => format(value) },
        },
        series: series.map((s) => ({
          name: s.name,
          type: 'bar',
          stack: stacked ? 'total' : undefined,
          barMaxWidth: 28,
          // Stacked parts are kept apart by a thin line of the card's own color; a single bar has a rounded end.
          itemStyle: {
            color: s.color,
            borderColor: INK.surface,
            borderWidth: stacked ? 1 : 0,
            borderRadius: stacked ? 0 : [4, 4, 0, 0],
          },
          data: s.values.map((value, i) => ({ value, itemStyle: faded[i] ? { opacity: 0.45 } : undefined })),
        })),
      },
      true,
    )
  }, [labels, series, faded, format])

  return <div ref={element} role="img" aria-label={ariaLabel} style={{ width: '100%', height }} />
}
