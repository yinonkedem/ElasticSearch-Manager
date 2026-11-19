/**
 * Keeps Hebrew complete: every text the UI translates has a Hebrew entry with the same {placeholders}, no entry is
 * left over, t() is never called at module level (it would keep the language the page loaded in), and no English
 * is shown without going through t().
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

import ts from 'typescript'
import { afterEach, describe, expect, it } from 'vitest'

import he from './he.json'
import { isolateLatin, setLanguage, t, tx } from '.'

const SRC = join(__dirname, '..')
const CALLS = new Set(['t', 'tx', 'msg'])
// Shown as they are in both languages: the product, Kibana, a file format.
const SAME_IN_BOTH = new Set(['ES Manager', 'Kibana', 'CSV'])
// Keys of module-level tables whose values are not shown to people (selectors, URLs, code).
const NOT_SHOWN = new Set(['target', 'path', 'href', 'method', 'query', 'pattern', 'example', 'code'])
// Props that people read; their English must go through t().
const VISIBLE = new Set([
  'title', 'label', 'placeholder', 'tooltip', 'okText', 'cancelText', 'description', 'message', 'extra', 'help',
  'tip', 'alt', 'aria-label', 'content', 'emptyText', 'subTitle', 'text', 'empty', 'note', 'hint', 'enterButton',
])

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' ? [] : sources(path)
    return /\.tsx?$/.test(name) && !/\.test\.|\.d\.ts$/.test(name) ? [path] : []
  })
}

interface Found {
  keys: Map<string, string> // key -> where
  moduleLevel: string[]
  untranslated: string[]
}

// Text inside <code> or <Typography.Text code> is a name (a file, a role), not a sentence.
function inCode(node: ts.Node, sf: ts.SourceFile): boolean {
  const element = node.parent
  if (!ts.isJsxElement(element)) return false
  const opening = element.openingElement
  return opening.tagName.getText(sf) === 'code' || opening.attributes.properties.some((a) => ts.isJsxAttribute(a) && a.name.getText(sf) === 'code')
}

// Examples of names are the same in both languages: patterns ("orders-*, logs-*"), paths, DNs, {{fields}}.
const code = (s: string) => /^[a-z0-9_.*/@:#-]+$/.test(s) || s.split(/\s+/).every((word) => /[{}*/_=@:]/.test(word))
const english = (s: string) => /[A-Za-z]{2,}/.test(s) && !code(s) && !/^[A-Z0-9_ ./-]{1,6}$/.test(s)

function scan(): Found {
  const found: Found = { keys: new Map(), moduleLevel: [], untranslated: [] }
  for (const file of sources(SRC)) {
    const where = relative(SRC, file)
    if (where === 'i18n/index.tsx') continue // t() itself
    const sf = ts.createSourceFile(file, readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
    const at = (node: ts.Node) => `${where}:${sf.getLineAndCharacterOfPosition(node.getStart(sf)).line + 1}`
    const visit = (node: ts.Node) => {
      if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && CALLS.has(node.expression.text)) {
        const [first] = node.arguments
        if (first && (ts.isStringLiteral(first) || ts.isNoSubstitutionTemplateLiteral(first))) {
          if (!found.keys.has(first.text)) found.keys.set(first.text, at(node))
        }
        if (node.expression.text !== 'msg') {
          let inside = false
          for (let p: ts.Node | undefined = node.parent; p; p = p.parent) if (ts.isFunctionLike(p)) inside = true
          if (!inside) found.moduleLevel.push(at(node))
        }
      }
      if (ts.isJsxText(node) && english(node.text.trim()) && !SAME_IN_BOTH.has(node.text.trim()) && !inCode(node, sf)) {
        found.untranslated.push(`${at(node)} "${node.text.trim()}"`)
      }
      // Tables of labels written at module level: their sentences must be marked with msg() to be translated.
      if (ts.isPropertyAssignment(node) && ts.isStringLiteral(node.initializer) && / /.test(node.initializer.text)) {
        let inFunction = false
        for (let p: ts.Node | undefined = node.parent; p; p = p.parent) if (ts.isFunctionLike(p)) inFunction = true
        const text = node.initializer.text
        if (!inFunction && english(text) && !SAME_IN_BOTH.has(text) && !NOT_SHOWN.has(node.name.getText(sf))) {
          found.untranslated.push(`${at(node)} ${node.name.getText(sf)}: "${text}"`)
        }
      }
      if (ts.isJsxAttribute(node) && node.initializer && ts.isStringLiteral(node.initializer)) {
        if (VISIBLE.has(node.name.getText(sf)) && english(node.initializer.text) && node.initializer.text !== 'ES Manager') {
          found.untranslated.push(`${at(node)} ${node.name.getText(sf)}="${node.initializer.text}"`)
        }
      }
      ts.forEachChild(node, visit)
    }
    visit(sf)
  }
  return found
}

const fields = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort()

describe('Hebrew catalog', () => {
  const found = scan()
  const catalog = he as Record<string, string>

  it('translates every text the UI shows', () => {
    const missing = [...found.keys].filter(([key]) => !(key in catalog) && !SAME_IN_BOTH.has(key)).map(([key, where]) => `${where}: ${key}`)
    expect(missing).toEqual([])
  })

  it('keeps the placeholders of each text', () => {
    const wrong = Object.entries(catalog).filter(([key, value]) => fields(key).join() !== fields(value).join())
    expect(wrong).toEqual([])
  })

  it('has no entries the UI no longer uses', () => {
    expect(Object.keys(catalog).filter((key) => !found.keys.has(key))).toEqual([])
  })

  it('never translates at module level', () => {
    expect(found.moduleLevel).toEqual([])
  })

  it('shows no English without t()', () => {
    expect(found.untranslated).toEqual([])
  })
})

describe('t()', () => {
  afterEach(() => setLanguage('en'))

  it('fills placeholders and keeps English as written', () => {
    expect(t('{count} indices', { count: 3 })).toBe('3 indices')
    expect(t('Not translated anywhere')).toBe('Not translated anywhere')
  })

  it('in Hebrew, keeps names left to right inside the sentence', () => {
    setLanguage('he')
    const named = t('Owner: {project}', { project: 'logs-*' })
    expect(named.startsWith('\u200f')).toBe(true) // a right-to-left mark first
    expect(named).toContain('\u2068logs-*\u2069') // the name isolated: never "*-logs"
    expect(t('{count} indices', { count: 3 })).toBe('\u200f3 indices') // the same words: still right to left
    expect(t('Not translated anywhere')).toBe('Not translated anywhere')
  })

  it('in Hebrew, keeps English words with symbols at their ends left to right', () => {
    const shown = (text: string) => isolateLatin(text).replaceAll('\u2066', '<').replaceAll('\u2069', '>')
    expect(shown('יש לתת pattern, למשל orders-*')).toBe('יש לתת pattern, למשל <orders-*>')
    expect(shown('שורות לוג (שדות @timestamp ו-message או log.*)')).toBe('שורות לוג (שדות <@timestamp> ו-message או <log.*>)')
    expect(shown('כתובת ldaps:// אחת')).toBe('כתובת <ldaps://> אחת')
    expect(shown('שמתחיל ב------BEGIN CERTIFICATE-----')).toBe('שמתחיל ב-<-----BEGIN CERTIFICATE----->')
    // Plain words, Hebrew prefixes, placeholders, percentages and brackets around Hebrew are left alone.
    for (const text of ['ה-data stream {name} עבר rollover (generation {generation})', 'מעל 85% Elasticsearch', '<ה-index template>']) {
      expect(isolateLatin(text)).toBe(text)
    }
  })

  it('takes React nodes as parameters', () => {
    const node = tx('Plan for {cluster}:', { cluster: 'prod-a' })
    expect(node).toBeTruthy()
  })
})
