/**
 * The help is complete in both languages and holds together: every article has its Hebrew twin with the same
 * audience, order and tour; links go to articles and pages that exist; tours named in articles exist and run
 * on the page their link opens; every page's help button finds an article.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'

import { describe, expect, it } from 'vitest'

import { ARTICLES, articlesFor, parseArticle } from './articles'
import { helpFor } from './pages'
import { findTour, TOURS } from './tours'

const slugs = new Set(ARTICLES.map((a) => a.slug))
const LINK = /\]\((\/[^)\s]*)\)/g
// Pages an article may link to (with ?tour=... when it starts a tour there).
const PAGES = [/^\/$/, /^\/requests(\/new)?$/, /^\/guides$/, /^\/projects$/, /^\/catalog$/, /^\/activity$/, /^\/advisor$/, /^\/reports$/, /^\/troubleshooting$/, /^\/admin\/[a-z]+$/]

describe('help articles', () => {
  it('exist in English and Hebrew, with the same audience, order and tour', () => {
    expect(slugs.size).toBeGreaterThanOrEqual(20)
    for (const slug of slugs) {
      const en = ARTICLES.find((a) => a.slug === slug && a.language === 'en')
      const he = ARTICLES.find((a) => a.slug === slug && a.language === 'he')
      expect(en, `${slug}.en.md`).toBeDefined()
      expect(he, `${slug}.he.md`).toBeDefined()
      expect([he?.audience, he?.order, he?.tour], slug).toEqual([en?.audience, en?.order, en?.tour])
      for (const article of [en, he]) {
        expect(article?.title && article.summary && article.body.trim(), `${slug}.${article?.language}`).toBeTruthy()
        expect(article?.body, `${slug}: front matter left in the body`).not.toMatch(/^---/)
      }
      expect(he?.body, `${slug}.he.md is in Hebrew`).toMatch(/[֐-׿]{20,}|[֐-׿]+(\s[֐-׿]+){5}/)
    }
  })

  it('link to articles and pages that exist, and their tours run on the page they open', () => {
    for (const article of ARTICLES) {
      for (const [, href] of article.body.matchAll(LINK)) {
        const url = new URL(href ?? '/', 'http://portal')
        const where = `${article.slug}.${article.language}: ${href}`
        if (url.pathname.startsWith('/help/')) {
          expect(slugs.has(url.pathname.slice('/help/'.length)), where).toBe(true)
          continue
        }
        expect(PAGES.some((page) => page.test(url.pathname)), where).toBe(true)
        const tour = url.searchParams.get('tour')
        if (tour) {
          expect(findTour(tour), where).toBeDefined()
          expect(findTour(tour)?.matches(url.pathname, url.searchParams), where).toBe(true)
        }
      }
      if (article.tour) expect(findTour(article.tour), `${article.slug}: tour ${article.tour}`).toBeDefined()
    }
  })

  it('are shown by audience', () => {
    const team = articlesFor('he', (audience) => audience === 'everyone')
    expect(team.every((a) => a.language === 'he' && a.audience === 'everyone')).toBe(true)
    expect(team[0]?.slug).toBe('getting-started')
    const all = articlesFor('en', () => true)
    expect(new Set(all.map((a) => a.audience))).toEqual(new Set(['everyone', 'viewer', 'admin']))
  })

  it("open from every page's help button", () => {
    const paths = ['/', '/requests', '/requests/new', '/requests/12', '/requests/12/edit', '/projects', '/projects/3',
      '/catalog', '/catalog/families/9', '/clusters/2', '/activity', '/advisor', '/reports', '/guides', '/guides/s3',
      '/admin/clusters', '/admin/environments', '/admin/telemetry', '/admin/audit', '/admin/notifications',
      '/admin/users', '/admin/directory', '/admin/automations', '/admin/automations/ad-group-like-role']
    for (const path of paths) {
      for (const [admin, viewer] of [[true, true], [false, true], [false, false]] as const) {
        expect(slugs.has(helpFor(path, admin, viewer)), `${path} (${admin ? 'admin' : viewer ? 'viewer' : 'team'})`).toBe(true)
      }
    }
  })

  it('read their front matter', () => {
    const article = parseArticle('x', 'en', '---\ntitle: A: b\naudience: admin\norder: 7\n---\n# Body\n')
    expect(article).toMatchObject({ title: 'A: b', audience: 'admin', order: 7, tour: null, body: '# Body\n' })
    expect(parseArticle('y', 'he', 'no front matter').audience).toBe('everyone')
  })
})

describe('tours', () => {
  it('point at elements the pages mark', () => {
    const marked = new Set<string>()
    const walk = (dir: string): void => {
      for (const name of readdirSync(dir)) {
        const path = join(dir, name)
        if (statSync(path).isDirectory()) walk(path)
        else if (/\.tsx$/.test(name) && !name.includes('.test.')) {
          for (const [, mark] of readFileSync(path, 'utf8').matchAll(/data-tour="([a-z-]+)"/g)) marked.add(mark ?? '')
        }
      }
    }
    walk(join(__dirname, '..'))
    for (const tour of TOURS) {
      for (const step of tour.steps) {
        const mark = /data-tour="([a-z-]+)"/.exec(step.target ?? '')?.[1]
        if (mark) expect(marked.has(mark), `${tour.id}: nothing has data-tour="${mark}"`).toBe(true)
      }
    }
  })

  it('have unique names and steps with words', () => {
    expect(new Set(TOURS.map((t) => t.id)).size).toBe(TOURS.length)
    for (const tour of TOURS) {
      expect(tour.steps.length, tour.id).toBeGreaterThan(1)
      for (const step of tour.steps) expect(step.title && step.description, tour.id).toBeTruthy()
    }
  })
})
