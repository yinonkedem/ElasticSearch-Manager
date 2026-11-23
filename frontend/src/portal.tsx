import { DownOutlined, ExportOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Dropdown, theme, Tooltip, Typography } from 'antd'
import { useLocation } from 'react-router'

import { api, unwrap, type PortalInfo, type PortalLink } from './api/client'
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

/** The portals of the other environments, as the DBA team listed them (Admin → Environments). */
export function usePortalLinks() {
  return useQuery({
    queryKey: ['portal-links'],
    queryFn: async (): Promise<PortalLink[]> => unwrap(await api.GET('/api/system/portal-links')),
    staleTime: 5 * 60_000,
  })
}

/**
 * The same kind of page in another portal. Every portal has the same pages, but its own clusters, projects and
 * requests (with other ids), so a link keeps the section and leaves out what is only this portal's.
 */
export function samePage(pathname: string): string {
  const [first, second] = pathname.split('/').filter(Boolean)
  if (!first || first === 'clusters') return '/'
  if ((first === 'admin' || first === 'help') && second) return `/${first}/${second}`
  return `/${first}`
}

/** A link to another portal, on the same kind of page; null for this portal's own address. */
export function portalHref(link: PortalLink, pathname: string): string | null {
  try {
    const base = new URL(`${link.url}/`)
    if (base.origin === window.location.origin) return null
    return new URL(samePage(pathname).slice(1), base).href
  } catch {
    return null
  }
}

export function ColorDot({ color }: { color: string | null | undefined }) {
  return (
    <span
      aria-hidden
      style={{ display: 'inline-block', width: 8, height: 8, borderRadius: '50%', background: color ?? '#52514e', flex: 'none' }}
    />
  )
}

/**
 * Links to the other environments' portals, next to this portal's name: each opens in a new tab, on the same kind
 * of page. The portals never connect to each other; these are links for the browser only.
 */
export function OtherPortals() {
  const { token } = theme.useToken()
  const location = useLocation()
  const links = usePortalLinks().data ?? []
  const shown = links.flatMap((link) => {
    const href = portalHref(link, location.pathname)
    return href ? [{ ...link, href }] : []
  })
  if (!shown.length) return null
  const label = (link: PortalLink) => t('{name} portal, in a new tab: {url}', { name: link.name, url: link.url })
  if (shown.length > 3) {
    return (
      <Dropdown
        trigger={['click']}
        menu={{
          items: shown.map((link) => ({
            key: link.url,
            label: (
              <a href={link.href} target="_blank" rel="noopener noreferrer" title={label(link)}>
                <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                  <ColorDot color={link.color} />
                  {link.name}
                </span>
              </a>
            ),
          })),
        }}
      >
        <Typography.Link style={{ whiteSpace: 'nowrap', fontSize: 13 }}>
          {t('Other environments')} <DownOutlined style={{ fontSize: 10 }} />
        </Typography.Link>
      </Dropdown>
    )
  }
  return (
    <nav aria-label={t('Other environments')} style={{ display: 'inline-flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
      <Typography.Text type="secondary" style={{ fontSize: 12, whiteSpace: 'nowrap' }}>
        {t('Other environments:')}
      </Typography.Text>
      {shown.map((link) => (
        <Tooltip key={link.url} title={label(link)}>
          <a
            href={link.href}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={label(link)}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 6,
              padding: '0 8px',
              lineHeight: '22px',
              fontSize: 12,
              fontWeight: 600,
              whiteSpace: 'nowrap',
              color: token.colorText,
              background: token.colorBgContainer,
              border: `1px solid ${token.colorBorder}`,
              borderRadius: 4,
            }}
          >
            <ColorDot color={link.color} />
            {link.name}
            <ExportOutlined style={{ fontSize: 10, opacity: 0.7 }} />
          </a>
        </Tooltip>
      ))}
    </nav>
  )
}
