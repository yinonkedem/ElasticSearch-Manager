import { dateLocale, ltr, t } from '../i18n'

const BYTE_UNITS = ['B', 'KB', 'MB', 'GB', 'TB', 'PB']
const DASH = '–'

// Numbers keep the same digits and separators in Hebrew; with a unit they stay left to right (ltr()).

export function bytes(value: number | null | undefined): string {
  if (value == null) return DASH
  let v = value
  let unit = 0
  while (Math.abs(v) >= 1024 && unit < BYTE_UNITS.length - 1) {
    v /= 1024
    unit += 1
  }
  return ltr(`${unit === 0 || v >= 100 ? Math.round(v) : v.toFixed(1)} ${BYTE_UNITS[unit]}`)
}

/** 1,284 / 12.9K / 4.2M */
export function count(value: number | null | undefined): string {
  if (value == null) return DASH
  if (Math.abs(value) < 10_000) return Math.round(value).toLocaleString('en-US')
  return ltr(new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 }).format(value))
}

export function rate(value: number | null | undefined): string {
  if (value == null) return DASH
  if (value === 0) return ltr('0 /s')
  if (value < 0.01) return ltr(`${Number(value.toPrecision(1))} /s`)
  if (value < 1) return ltr(`${value.toFixed(2)} /s`)
  return ltr(`${value < 10 ? value.toFixed(1) : count(value)} /s`)
}

export function pct(value: number | null | undefined): string {
  return value == null ? DASH : `${Math.round(value)}%`
}

export function ms(value: number | null | undefined): string {
  return value == null ? DASH : ltr(value < 1000 ? `${Math.round(value)} ms` : `${(value / 1000).toFixed(1)} s`)
}

export function ago(iso: string | null | undefined): string {
  if (!iso) return t('never')
  const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000)
  if (seconds < 60) return t('{n} s ago', { n: Math.round(seconds) })
  if (seconds < 3600) return t('{n} min ago', { n: Math.round(seconds / 60) })
  if (seconds < 86400) return t('{n} h ago', { n: Math.round(seconds / 3600) })
  return t('{n} d ago', { n: Math.round(seconds / 86400) })
}

export function dateTime(value: string | number | null | undefined): string {
  if (value == null || value === '') return DASH
  return new Date(value).toLocaleString(dateLocale(), { dateStyle: 'medium', timeStyle: 'short' })
}

export function date(value: string | number | null | undefined): string {
  if (value == null || value === '') return DASH
  return new Date(value).toLocaleDateString(dateLocale(), { dateStyle: 'medium' })
}

export function daysUntil(iso: string | null | undefined): number | null {
  if (!iso) return null
  return Math.floor((new Date(iso).getTime() - Date.now()) / 86_400_000)
}
