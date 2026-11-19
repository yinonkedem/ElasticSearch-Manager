import { useQuery } from '@tanstack/react-query'

import { api, unwrap, type PortalInfo } from './api/client'
import { t } from './i18n'

/** Which environment this portal serves. Each isolated network has its own portal. */
export function usePortal() {
  return useQuery({
    queryKey: ['portal'],
    queryFn: async () => unwrap(await api.GET('/api/portal')),
    staleTime: Infinity,
    retry: 1,
  })
}

/** The colored bar across the top of every page: only when this portal has an environment. */
export function bannerBorder(portal: PortalInfo | undefined): string {
  return `4px solid ${portal?.name ? portal.color : 'transparent'}`
}

/** White or near-black text, whichever reads better on the given background (WCAG contrast). */
export function readableText(hex: string): string {
  const channels = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
  const [r, g, b] = channels.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)) as [number, number, number]
  const luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
  return (1.05 / (luminance + 0.05)) >= 4.5 ? '#ffffff' : '#0b0b0b'
}

/** The environment name on its color: shown in the header and on the sign-in page. */
export function EnvironmentTag({ portal, size = 'normal' }: { portal: PortalInfo | undefined; size?: 'normal' | 'large' }) {
  if (!portal?.name) return null
  return (
    <span
      title={t('This portal shows the {name} environment', { name: portal.name })}
      style={{
        background: portal.color,
        color: readableText(portal.color),
        display: 'inline-block',
        lineHeight: size === 'large' ? '24px' : '20px',
        padding: size === 'large' ? '2px 14px' : '1px 10px',
        borderRadius: 4,
        fontWeight: 700,
        fontSize: size === 'large' ? 15 : 13,
        letterSpacing: 0.6,
        textTransform: 'uppercase',
        whiteSpace: 'nowrap',
      }}
    >
      {portal.name}
    </span>
  )
}
