/**
 * The Troubleshooting page's articles: common Elasticsearch problems, how to see them and how to fix them, one
 * Markdown file per problem and language (articles/<key>.en.md, <key>.he.md), shipped with the portal. The key
 * is also the backend's topic (esm/troubleshooting.py), which says where the scans found the problem. Front matter:
 *
 *   ---
 *   title: A node's service stopped
 *   summary: One sentence for the list.
 *   category: nodes          nodes | health | resources | data | portal
 *   order: 10                the place in its category
 *   ---
 */
import type { Language } from '../i18n'
import { msg } from '../i18n'

export interface TroubleArticle {
  slug: string
  language: Language
  title: string
  summary: string
  category: string
  order: number
  body: string
}

export const CATEGORIES: { key: string; title: string }[] = [
  { key: 'nodes', title: msg('Nodes and servers') },
  { key: 'health', title: msg('Cluster health and shards') },
  { key: 'resources', title: msg('Disk, memory and CPU') },
  { key: 'data', title: msg('Indices, mappings and snapshots') },
  { key: 'portal', title: msg('ES Manager and the clusters') },
]

const FILES = import.meta.glob('./articles/*.md', { query: '?raw', import: 'default', eager: true }) as Record<string, string>
const NAME = /\/([a-z0-9-]+)\.(en|he)\.md$/

export function parseTrouble(slug: string, language: Language, text: string): TroubleArticle {
  const clean = text.replace(/^﻿/, '').replace(/\r\n?/g, '\n')
  const match = /^---\n([\s\S]*?)\n---\n?/.exec(clean)
  const meta: Record<string, string> = {}
  for (const line of (match?.[1] ?? '').split('\n')) {
    const at = line.indexOf(':')
    if (at > 0) meta[line.slice(0, at).trim()] = line.slice(at + 1).trim()
  }
  return {
    slug,
    language,
    title: meta.title || slug,
    summary: meta.summary ?? '',
    category: CATEGORIES.some((c) => c.key === meta.category) ? (meta.category ?? 'health') : 'health',
    order: Number(meta.order) || 999,
    body: match ? clean.slice(match[0].length) : clean,
  }
}

export const TROUBLES: TroubleArticle[] = Object.entries(FILES)
  .flatMap(([path, text]) => {
    const name = NAME.exec(path)
    return name ? [parseTrouble(name[1] ?? '', name[2] as Language, text)] : []
  })
  .sort((a, b) => a.order - b.order || a.slug.localeCompare(b.slug))

/** The article in this language (English when it has no translation). */
export function findTrouble(slug: string, language: Language): TroubleArticle | undefined {
  return TROUBLES.find((a) => a.slug === slug && a.language === language) ?? TROUBLES.find((a) => a.slug === slug && a.language === 'en')
}

/** Every article, in this language. */
export function troublesIn(language: Language): TroubleArticle[] {
  return [...new Set(TROUBLES.map((a) => a.slug))].map((slug) => findTrouble(slug, language)).filter((a): a is TroubleArticle => !!a)
}
