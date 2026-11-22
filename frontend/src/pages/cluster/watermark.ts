import type { ReportWatermark } from '../../api/client'
import { t } from '../../i18n'
import { bytes } from '../../utils/format'

/** The low disk watermark in words: 85%, "85%, or 200 GB free on large disks", "100 GB free", off. */
export function watermarkText(watermark: ReportWatermark | null | undefined): string {
  if (!watermark) return '85%'
  if (watermark.kind === 'off') return t('off')
  if (watermark.kind === 'bytes') return t('{free} free', { free: bytes(watermark.free_bytes) })
  return watermark.headroom_bytes
    ? t('{pct}%, or {free} free on large disks', { pct: watermark.pct, free: bytes(watermark.headroom_bytes) })
    : `${watermark.pct}%`
}
