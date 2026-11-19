/**
 * The portal's own help: Markdown articles in help/articles, one file per language (<slug>.en.md, <slug>.he.md),
 * shipped with the portal (they work offline, and come with every upgrade). Each starts with a few lines of
 * front matter:
 *
 *   ---
 *   title: Ask for Elasticsearch
 *   summary: One sentence for the list.
 *   audience: everyone        everyone | viewer (who sees the clusters) | admin (the DBA team)
 *   order: 20                 the place in its list
 *   tour: request             optional: the tour that shows it on the page (help/tours.ts)
 *   ---
 *
 * Organizations write their own guides in Guides; this help explains ES Manager itself.
 */
import type { Language } from '../i18n'

export type Audience = 'everyone' | 'viewer' | 'admin'

export interface HelpArticle {
  slug: string
  language: Language
  title: string
  summary: string
  audience: Audience
  order: number
  tour: string | null
  body: string
}

const FILES = import.meta.glob('./articles/*.md', { query: '?raw', import: 'default', eager: true }) as Record<string, string>
const NAME = /\/([a-z0-9-]+)\.(en|he)\.md$/
const AUDIENCES: readonly Audience[] = ['everyone', 'viewer', 'admin']

/** The front matter and the body of one file. */
export function parseArticle(slug: string, language: Language, text: string): HelpArticle {
  const match = /^---\n([\s\S]*?)\n---\n?/.exec(text.replace(/^﻿/, '').replace(/\r\n?/g, '\n'))
  const meta: Record<string, string> = {}
  for (const line of (match?.[1] ?? '').split('\n')) {
    const at = line.indexOf(':')
    if (at > 0) meta[line.slice(0, at).trim()] = line.slice(at + 1).trim()
  }
  const audience = AUDIENCES.includes(meta.audience as Audience) ? (meta.audience as Audience) : 'everyone'
  return {
    slug,
    language,
    title: meta.title || slug,
    summary: meta.summary ?? '',
    audience,
    order: Number(meta.order) || 999,
    tour: meta.tour || null,
    body: match ? text.replace(/\r\n?/g, '\n').slice(match[0].length) : text,
  }
}

export const ARTICLES: HelpArticle[] = Object.entries(FILES)
  .flatMap(([path, text]) => {
    const name = NAME.exec(path)
    return name ? [parseArticle(name[1] ?? '', name[2] as Language, text)] : []
  })
  .sort((a, b) => a.order - b.order || a.slug.localeCompare(b.slug))

/** The article in this language (English when it has no translation). */
export function findArticle(slug: string, language: Language): HelpArticle | undefined {
  return ARTICLES.find((a) => a.slug === slug && a.language === language) ?? ARTICLES.find((a) => a.slug === slug && a.language === 'en')
}

/** Every article this person may read, in their language. */
export function articlesFor(language: Language, can: (audience: Audience) => boolean): HelpArticle[] {
  const slugs = [...new Set(ARTICLES.map((a) => a.slug))]
  return slugs
    .map((slug) => findArticle(slug, language))
    .filter((a): a is HelpArticle => !!a && can(a.audience))
    .sort((a, b) => a.order - b.order)
}
