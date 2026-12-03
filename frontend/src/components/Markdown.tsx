/**
 * Guides and runbooks are Markdown, shown by this small renderer: headings, paragraphs, lists (numbered steps,
 * checklists), code blocks with a Copy button, tables, quotes and GitHub-style notes ("> [!WARNING]"), links,
 * and pictures stored in the portal. It builds React elements and never inserts HTML, so a guide cannot run
 * scripts; links may only go to http(s), mailto or the portal itself, and pictures only come from the portal.
 *
 * Each block finds its own direction: a Hebrew paragraph reads right to left even when it starts with an
 * English word, an English one left to right, code always left to right.
 */
import { CopyOutlined } from '@ant-design/icons'
import { Alert, App, Button, Checkbox } from 'antd'
import { Fragment, type ReactNode, useMemo } from 'react'
import { Link } from 'react-router'

import { t } from '../i18n'
import { copyText } from './KeysModal'

export type AlertKind = 'note' | 'tip' | 'important' | 'warning' | 'caution'
export type Align = 'left' | 'right' | 'center' | null

export interface ListItem {
  task: boolean | null // a checklist item: checked or not; null for a plain item
  blocks: Block[]
}

export type Block =
  | { type: 'heading'; level: number; text: string; id: string }
  | { type: 'paragraph'; text: string }
  | { type: 'code'; lang: string; text: string }
  | { type: 'list'; ordered: boolean; start: number; items: ListItem[] }
  | { type: 'quote'; alert: AlertKind | null; blocks: Block[] }
  | { type: 'table'; header: string[]; align: Align[]; rows: string[][] }
  | { type: 'rule' }

const FENCE = /^ {0,3}(`{3,}|~{3,})\s*([^\s`]*)[^`]*$/
const HEADING = /^ {0,3}(#{1,6})(?:\s+(.*?))?(?:\s+#+)?\s*$/
export const RULE = /^ {0,3}([-*_])(?:\s*\1){2,}\s*$/
const QUOTE = /^ {0,3}>\s?/
const ITEM = /^(\s*)([-*+]|\d{1,9}[.)])(?:\s+(.*))?$/
export const TABLE_SEPARATOR = /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$/
const ALERT = /^\[!(note|tip|important|warning|caution)\]\s*$/i
const TASK = /^\[([ xX])\](?:\s+|$)/

function indentOf(line: string): number {
  return line.length - line.trimStart().length
}

function cells(line: string): string[] {
  let row = line.trim()
  if (row.startsWith('|')) row = row.slice(1)
  if (row.endsWith('|') && !row.endsWith('\\|')) row = row.slice(0, -1)
  return row.split(/(?<!\\)\|/).map((cell) => cell.trim().replaceAll('\\|', '|'))
}

function startsBlock(line: string, next: string | undefined): boolean {
  return (
    FENCE.test(line) ||
    HEADING.test(line) ||
    RULE.test(line) ||
    QUOTE.test(line) ||
    ITEM.test(line) ||
    (line.includes('|') && next !== undefined && TABLE_SEPARATOR.test(next) && next.includes('-'))
  )
}

/** The text of a heading as an anchor: letters of any language and digits, words joined by "-". */
function anchor(text: string): string {
  return (
    text
      .toLowerCase()
      .replace(/[`*_~[\]()!]/g, '')
      .replace(/[^\p{L}\p{N}\s-]/gu, '')
      .trim()
      .replace(/\s+/g, '-') || 'section'
  )
}

function parseList(lines: string[], from: number): [Block, number] {
  const first = ITEM.exec(lines[from] ?? '')
  const base = first?.[1]?.length ?? 0
  const ordered = /\d/.test(first?.[2] ?? '')
  const start = ordered ? Number.parseInt(first?.[2] ?? '1', 10) : 1
  const items: ListItem[] = []
  let i = from
  while (i < lines.length) {
    const match = ITEM.exec(lines[i] ?? '')
    if (!match || Math.abs((match[1] ?? '').length - base) > 1 || /\d/.test(match[2] ?? '') !== ordered) break
    const content = (match[1] ?? '').length + (match[2] ?? '').length + 1
    const own: string[] = [match[3] ?? '']
    i += 1
    while (i < lines.length) {
      const line = lines[i] ?? ''
      if (!line.trim()) {
        let j = i
        while (j < lines.length && !(lines[j] ?? '').trim()) j += 1
        if (j < lines.length && indentOf(lines[j] ?? '') >= Math.min(content, base + 2)) {
          own.push('')
          i += 1
          continue
        }
        break
      }
      const indent = indentOf(line)
      if (indent >= base + 2) {
        own.push(line.slice(Math.min(indent, content)))
      } else if (!startsBlock(line, lines[i + 1]) && (own[own.length - 1] ?? '').trim()) {
        own.push(line.trim()) // a line that continues the item's text
      } else {
        break
      }
      i += 1
    }
    const task = TASK.exec(own[0] ?? '')
    if (task) own[0] = (own[0] ?? '').slice(task[0].length)
    items.push({ task: task ? task[1] !== ' ' : null, blocks: parseBlocks(own) })
    // A blank line between items keeps the list going.
    let j = i
    while (j < lines.length && !(lines[j] ?? '').trim()) j += 1
    const next = ITEM.exec(lines[j] ?? '')
    if (j > i && next && Math.abs((next[1] ?? '').length - base) <= 1 && /\d/.test(next[2] ?? '') === ordered) i = j
  }
  return [{ type: 'list', ordered, start, items }, i]
}

function parseBlocks(lines: string[]): Block[] {
  const blocks: Block[] = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i] ?? ''
    if (!line.trim()) {
      i += 1
      continue
    }
    const fence = FENCE.exec(line)
    if (fence) {
      const marker = fence[1] ?? '```'
      const code: string[] = []
      i += 1
      while (i < lines.length && !new RegExp(`^ {0,3}${marker[0] === '`' ? '`' : '~'}{${marker.length},}\\s*$`).test(lines[i] ?? '')) {
        code.push(lines[i] ?? '')
        i += 1
      }
      blocks.push({ type: 'code', lang: fence[2] ?? '', text: code.join('\n') })
      i += 1
      continue
    }
    const heading = HEADING.exec(line)
    if (heading) {
      const text = (heading[2] ?? '').trim()
      blocks.push({ type: 'heading', level: (heading[1] ?? '#').length, text, id: '' })
      i += 1
      continue
    }
    if (RULE.test(line)) {
      blocks.push({ type: 'rule' })
      i += 1
      continue
    }
    if (QUOTE.test(line)) {
      const quoted: string[] = []
      while (i < lines.length && QUOTE.test(lines[i] ?? '')) {
        quoted.push((lines[i] ?? '').replace(QUOTE, ''))
        i += 1
      }
      const kind = ALERT.exec((quoted[0] ?? '').trim())
      blocks.push({
        type: 'quote',
        alert: kind ? ((kind[1] ?? 'note').toLowerCase() as AlertKind) : null,
        blocks: parseBlocks(kind ? quoted.slice(1) : quoted),
      })
      continue
    }
    if (ITEM.test(line)) {
      const [list, next] = parseList(lines, i)
      blocks.push(list)
      i = next
      continue
    }
    const separator = lines[i + 1]
    if (line.includes('|') && separator !== undefined && TABLE_SEPARATOR.test(separator) && separator.includes('-')) {
      const header = cells(line)
      const align = cells(separator).map((cell): Align => {
        const left = cell.startsWith(':')
        const right = cell.endsWith(':')
        return left && right ? 'center' : right ? 'right' : left ? 'left' : null
      })
      const rows: string[][] = []
      i += 2
      while (i < lines.length && (lines[i] ?? '').includes('|') && (lines[i] ?? '').trim()) {
        rows.push(cells(lines[i] ?? ''))
        i += 1
      }
      blocks.push({ type: 'table', header, align, rows })
      continue
    }
    const paragraph: string[] = [line.trim()]
    i += 1
    while (i < lines.length && (lines[i] ?? '').trim() && !startsBlock(lines[i] ?? '', lines[i + 1])) {
      paragraph.push((lines[i] ?? '').trim())
      i += 1
    }
    blocks.push({ type: 'paragraph', text: paragraph.join('\n') })
  }
  return blocks
}

function numberHeadings(blocks: Block[], seen: Map<string, number>): void {
  for (const block of blocks) {
    if (block.type === 'heading') {
      const base = anchor(block.text)
      const count = seen.get(base) ?? 0
      seen.set(base, count + 1)
      block.id = count ? `${base}-${count + 1}` : base
    } else if (block.type === 'quote') {
      numberHeadings(block.blocks, seen)
    } else if (block.type === 'list') {
      for (const item of block.items) numberHeadings(item.blocks, seen)
    }
  }
}

/** The blocks of a Markdown text. */
export function parseMarkdown(markdown: string): Block[] {
  const blocks = parseBlocks(markdown.replace(/^﻿/, '').replace(/\r\n?/g, '\n').replaceAll('\t', '    ').split('\n'))
  numberHeadings(blocks, new Map())
  return blocks
}

/** The headings of a guide (levels 1 to 3), for its table of contents. */
export function outline(markdown: string): { level: number; text: string; id: string }[] {
  return parseMarkdown(markdown).flatMap((block) =>
    block.type === 'heading' && block.level <= 3 ? [{ level: block.level, text: plainText(block.text), id: block.id }] : [],
  )
}

/** Inline Markdown as plain text (for the table of contents and directions). */
export function plainText(text: string): string {
  return text
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/[`*~]|(?<![\p{L}\p{N}])_|_(?![\p{L}\p{N}])/gu, '')
}

const HEBREW = /[֐-׿]/g
const LATIN = /[A-Za-z]/g

/** Right to left when the text is mostly Hebrew; code and links do not count. */
export function direction(text: string): 'rtl' | 'ltr' | undefined {
  const words = text.replace(/`[^`]*`/g, ' ').replace(/\]\([^)]*\)/g, ']').replace(/https?:\/\/\S+/g, ' ')
  const hebrew = words.match(HEBREW)?.length ?? 0
  const latin = words.match(LATIN)?.length ?? 0
  if (!hebrew && !latin) return undefined
  return hebrew * 2 >= latin ? 'rtl' : 'ltr'
}

/**
 * A block's direction inside a document: its own when it holds a sentence of the other language, the
 * document's when it is a few words (a heading such as "Dataset" in a Hebrew guide stays on the right).
 */
export function blockDirection(text: string, documentDirection?: 'rtl' | 'ltr'): 'rtl' | 'ltr' | undefined {
  const own = direction(text)
  if (!own || !documentDirection || own === documentDirection) return own ?? documentDirection
  return plainText(text).trim().split(/\s+/).length < 4 ? documentDirection : own
}

function blockText(block: Block): string {
  switch (block.type) {
    case 'heading':
    case 'paragraph':
      return block.text
    case 'list':
      return block.items.map((item) => item.blocks.map(blockText).join(' ')).join(' ')
    case 'quote':
      return block.blocks.map(blockText).join(' ')
    case 'table':
      return [...block.header, ...block.rows.flat()].join(' ')
    default:
      return ''
  }
}

// ------------------------------------------------------------------ links and pictures
const CONTROL = /[\u0000- \u007F\\]/

/** Where a link may go: http(s), mailto, or a path in the portal; anything else (javascript:, data:) is refused. */
export function safeHref(url: string): string | null {
  if (!url || CONTROL.test(url)) return null
  if (/^(https?:\/\/|mailto:)/i.test(url)) return url
  if (/^[a-z][a-z0-9+.-]*:/i.test(url) || url.startsWith('//')) return null
  return url
}

/** Pictures come from the portal only (the page may not load anything from elsewhere). */
export function safeImage(src: string): string | null {
  return src.startsWith('/') && !src.startsWith('//') && !CONTROL.test(src) ? src : null
}

export const PUNCTUATION = /[!-/:-@[-`{-~]/
const WORD = /[\p{L}\p{N}]/u
const AUTOLINK = /^<((?:https?:\/\/|mailto:)[^\s<>]+)>/i
// A web address in the text: up to a space, without the punctuation that ends a sentence.
export const BARE_URL = /^https?:\/\/[^\s<]*[^\s<.,:;"')\]!?]/i

/** A piece of a code block: as written, or a value the person filled in (shown highlighted). */
export interface CodeSegment {
  text: string
  filled?: boolean
}

/** What a page may change in how Markdown shows (runbooks: their links and their commands with your values). */
export interface MarkdownOptions {
  /** A relative link ("01-deploy.md", "scripts/x.sh") -> its page in the portal; null when it has none. */
  link?: (href: string) => string | null
  /** A code block's text -> what to show (and copy) in its place. */
  code?: (text: string, lang: string) => CodeSegment[]
}

interface Context {
  key: number
  options?: MarkdownOptions
}

function linkEnd(text: string, open: number): { label: string; url: string; end: number } | null {
  let depth = 0
  for (let i = open; i < text.length; i += 1) {
    const c = text[i]
    if (c === '\\') {
      i += 1
    } else if (c === '`') {
      const close = text.indexOf('`', i + 1)
      if (close < 0) return null
      i = close
    } else if (c === '[') {
      depth += 1
    } else if (c === ']') {
      depth -= 1
      if (depth === 0) {
        const target = /^\(\s*<?([^\s<>()]*(?:\([^\s()]*\)[^\s<>()]*)*)>?(?:\s+"[^"]*")?\s*\)/.exec(text.slice(i + 1))
        if (!target) return null
        return { label: text.slice(open + 1, i), url: target[1] ?? '', end: i + 1 + target[0].length }
      }
    }
  }
  return null
}

function Anchor({ href, children, options }: { href: string; children: ReactNode; options?: MarkdownOptions }) {
  if (options?.link && !/^[a-z][a-z0-9+.-]*:/i.test(href) && !href.startsWith('/') && !href.startsWith('#')) {
    const page = options.link(href)
    if (page) return <Link to={page}>{children}</Link>
    return (
      <span className="esm-md-missing" title={t('Not in the portal: only in git')}>
        {children}
      </span>
    )
  }
  const safe = safeHref(href)
  if (!safe) return <span>{children}</span>
  if (safe.startsWith('/') && !safe.startsWith('/api/')) return <Link to={safe}>{children}</Link>
  if (safe.startsWith('#') || !/^[a-z]+:/i.test(safe)) return <a href={safe}>{children}</a>
  return (
    <a href={safe} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  )
}

function Picture({ src, alt }: { src: string; alt: string }) {
  const safe = safeImage(src)
  if (!safe) return <span className="esm-md-missing">{t('[picture: {name}]', { name: alt || src })}</span>
  return (
    <a href={safe} target="_blank" rel="noopener noreferrer">
      <img src={safe} alt={alt} loading="lazy" />
    </a>
  )
}

/**
 * Where an emphasis marker may close: the next `marker` at or after `min`, reading from `from`; escaped signs
 * ("\\*") and code ("`*`") inside the emphasis are skipped. -1 when there is none.
 */
function closerOf(text: string, marker: string, from: number, min: number): number {
  for (let i = from; i < text.length; i += 1) {
    const c = text[i]
    if (c === '\\' && PUNCTUATION.test(text[i + 1] ?? '')) {
      i += 1
    } else if (c === '`') {
      const ticks = /^`+/.exec(text.slice(i))?.[0] ?? '`'
      const close = text.indexOf(ticks, i + ticks.length)
      i = (close > i ? close : i) + ticks.length - 1
    } else if (i >= min && text.startsWith(marker, i)) {
      return i
    }
  }
  return -1
}

/** A piece of inline Markdown: what `parseInline` finds in a line of text. */
export type Inline =
  | { type: 'text'; text: string }
  | { type: 'break' }
  | { type: 'code'; text: string }
  | { type: 'image'; src: string; alt: string }
  | { type: 'link'; href: string; children: Inline[] }
  | { type: 'strong' | 'em' | 'del'; children: Inline[] }

/**
 * Inline Markdown: code, bold, italic, strikethrough, links, pictures, web addresses and line breaks. A web address
 * in the text of a link stays text (a link holds no other link).
 */
export function parseInline(text: string, inLink = false): Inline[] {
  const out: Inline[] = []
  let plain = ''
  const push = (node: Inline) => {
    if (plain) out.push({ type: 'text', text: plain })
    plain = ''
    out.push(node)
  }
  let i = 0
  while (i < text.length) {
    const c = text[i] ?? ''
    const rest = text.slice(i)
    if (c === '\\' && PUNCTUATION.test(text[i + 1] ?? '')) {
      plain += text[i + 1]
      i += 2
      continue
    }
    if (c === '\n') {
      push({ type: 'break' })
      i += 1
      continue
    }
    if (c === '`') {
      const ticks = /^`+/.exec(rest)?.[0] ?? '`'
      const close = text.indexOf(ticks, i + ticks.length)
      if (close > i) {
        push({ type: 'code', text: text.slice(i + ticks.length, close).replace(/^ (.+) $/, '$1') })
        i = close + ticks.length
        continue
      }
      plain += ticks
      i += ticks.length
      continue
    }
    if (c === '!' && text[i + 1] === '[') {
      const link = linkEnd(text, i + 1)
      if (link) {
        push({ type: 'image', src: link.url, alt: plainText(link.label) })
        i = link.end
        continue
      }
    }
    if (c === '[') {
      const link = linkEnd(text, i)
      if (link) {
        push({ type: 'link', href: link.url, children: parseInline(link.label, true) })
        i = link.end
        continue
      }
    }
    if (c === '<' && !inLink) {
      const auto = AUTOLINK.exec(rest)
      if (auto) {
        push({ type: 'link', href: auto[1] ?? '', children: [{ type: 'text', text: auto[1] ?? '' }] })
        i += auto[0].length
        continue
      }
    }
    if ((c === 'h' || c === 'H') && !inLink && (i === 0 || /[\s(]/.test(text[i - 1] ?? ''))) {
      const url = BARE_URL.exec(rest)
      if (url) {
        push({ type: 'link', href: url[0], children: [{ type: 'text', text: url[0] }] })
        i += url[0].length
        continue
      }
    }
    if (c === '*' || c === '_' || c === '~') {
      const double = text[i + 1] === c
      const marker = double ? c + c : c
      const before = text[i - 1] ?? ' '
      const after = text[i + marker.length] ?? ' '
      // "_" inside a word (snake_case) is a letter, not emphasis; "~" works doubled only.
      const opens = after.trim() !== '' && !(c === '_' && WORD.test(before)) && (c !== '~' || double)
      if (opens) {
        let close = closerOf(text, marker, i + marker.length, i + marker.length + 1)
        while (close > 0) {
          const inside = text[close - 1] ?? ' '
          const following = text[close + marker.length] ?? ' '
          const ok = inside.trim() !== '' && !(c === '_' && WORD.test(following)) && (double || text[close + 1] !== c)
          if (ok) break
          close = closerOf(text, marker, close + 1, close + 1)
        }
        if (close > 0) {
          const children = parseInline(text.slice(i + marker.length, close), inLink)
          push({ type: c === '~' ? 'del' : double ? 'strong' : 'em', children })
          i = close + marker.length
          continue
        }
      }
      plain += marker
      i += marker.length
      continue
    }
    plain += c
    i += 1
  }
  if (plain) out.push({ type: 'text', text: plain })
  return out
}

function renderInline(nodes: Inline[], ctx: Context): ReactNode[] {
  return nodes.map((node) => {
    switch (node.type) {
      case 'text':
        return node.text
      case 'break':
        return <br key={ctx.key++} />
      case 'code':
        return <code key={ctx.key++}>{node.text}</code>
      case 'image':
        return <Picture key={ctx.key++} src={node.src} alt={node.alt} />
      case 'link':
        return (
          <Anchor key={ctx.key++} href={node.href} options={ctx.options}>
            {renderInline(node.children, ctx)}
          </Anchor>
        )
      case 'strong':
        return <strong key={ctx.key++}>{renderInline(node.children, ctx)}</strong>
      case 'em':
        return <em key={ctx.key++}>{renderInline(node.children, ctx)}</em>
      default:
        return <del key={ctx.key++}>{renderInline(node.children, ctx)}</del>
    }
  })
}

function inline(text: string, ctx: Context): ReactNode[] {
  return renderInline(parseInline(text), ctx)
}

// ------------------------------------------------------------------ blocks
const ALERTS: Record<AlertKind, 'info' | 'success' | 'warning' | 'error'> = {
  note: 'info',
  tip: 'success',
  important: 'info',
  warning: 'warning',
  caution: 'error',
}

export function alertLabel(kind: AlertKind): string {
  switch (kind) {
    case 'note':
      return t('Note')
    case 'tip':
      return t('Tip')
    case 'important':
      return t('Important')
    case 'warning':
      return t('Warning')
    default:
      return t('Caution')
  }
}

/** A block of code with a Copy button; `segments` shows filled-in values highlighted (copied as plain text). */
export function CodeBlock({ lang, text, segments, actions }: { lang: string; text: string; segments?: CodeSegment[]; actions?: ReactNode }) {
  const { message } = App.useApp()
  const shown = segments ?? [{ text }]
  const copied = shown.map((segment) => segment.text).join('')
  return (
    <div className="esm-md-code">
      <div className="esm-md-code-bar">
        <span>{lang}</span>
        <span>
          {actions}
          <Button
          size="small"
          type="text"
          icon={<CopyOutlined />}
          aria-label={t('Copy the code')}
          onClick={() => copyText(copied, () => void message.success(t('Copied')), () => void message.info(t('Select the text and copy it')))}
          >
            {t('Copy')}
          </Button>
        </span>
      </div>
      <pre dir="ltr">
        <code>
          {shown.map((segment, n) =>
            segment.filled ? (
              <mark key={n} className="esm-md-var">
                {segment.text}
              </mark>
            ) : (
              <Fragment key={n}>{segment.text}</Fragment>
            ),
          )}
        </code>
      </pre>
    </div>
  )
}

export interface Checklist {
  checked: ReadonlySet<number>
  toggle: (index: number) => void
}

interface RenderState extends Context {
  task: number
  checklist?: Checklist
  dir?: 'rtl' | 'ltr' // the whole document's
}

function render(blocks: Block[], state: RenderState, tight = false): ReactNode[] {
  return blocks.map((block) => {
    const key = state.key++
    switch (block.type) {
      case 'heading': {
        const Tag = `h${Math.min(6, block.level + 1)}` as 'h2'
        return (
          <Tag key={key} id={block.id} dir={blockDirection(block.text, state.dir)}>
            {inline(block.text, state)}
          </Tag>
        )
      }
      case 'paragraph':
        return tight ? (
          <Fragment key={key}>{inline(block.text, state)}</Fragment>
        ) : (
          <p key={key} dir={blockDirection(block.text, state.dir)}>
            {inline(block.text, state)}
          </p>
        )
      case 'code':
        return (
          <CodeBlock key={key} lang={block.lang} text={block.text} segments={state.options?.code?.(block.text, block.lang)} />
        )
      case 'rule':
        return <hr key={key} />
      case 'quote':
        if (block.alert) {
          return (
            <Alert
              key={key}
              className="esm-md-alert"
              type={ALERTS[block.alert]}
              showIcon
              title={alertLabel(block.alert)}
              description={<div dir={blockDirection(blockText(block), state.dir)}>{render(block.blocks, state)}</div>}
            />
          )
        }
        return (
          <blockquote key={key} dir={blockDirection(blockText(block), state.dir)}>
            {render(block.blocks, state)}
          </blockquote>
        )
      case 'table':
        return (
          <div key={key} className="esm-md-table" dir={blockDirection(blockText(block), state.dir)}>
            <table>
              <thead>
                <tr>
                  {block.header.map((cell, n) => (
                    <th key={n} style={{ textAlign: block.align[n] ?? undefined }}>
                      {inline(cell, state)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {block.rows.map((row, r) => (
                  <tr key={r}>
                    {block.header.map((_, n) => (
                      <td key={n} style={{ textAlign: block.align[n] ?? undefined }}>
                        {inline(row[n] ?? '', state)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      case 'list': {
        const ListTag = block.ordered ? 'ol' : 'ul'
        const single = block.items.every((item) => item.blocks.length <= 1)
        return (
          <ListTag
            key={key}
            start={block.ordered && block.start !== 1 ? block.start : undefined}
            dir={blockDirection(blockText(block), state.dir)}
            className={block.items.some((item) => item.task !== null) ? 'esm-md-tasks' : undefined}
          >
            {block.items.map((item, n) => {
              if (item.task === null) return <li key={n}>{render(item.blocks, state, single)}</li>
              const index = state.task++
              const checklist = state.checklist
              const done = checklist ? checklist.checked.has(index) : item.task
              return (
                <li key={n} className="esm-md-task">
                  <Checkbox checked={done} disabled={!checklist} onChange={() => checklist?.toggle(index)}>
                    <span className={done ? 'esm-md-done' : undefined}>{render(item.blocks, state, single)}</span>
                  </Checkbox>
                </li>
              )
            })}
          </ListTag>
        )
      }
      default:
        return null
    }
  })
}

/** Counts the checklist items of a text (for "3 of 7 steps done"). */
export function countTasks(markdown: string): number {
  const count = (blocks: Block[]): number =>
    blocks.reduce((sum, block) => {
      if (block.type === 'list') return sum + block.items.reduce((n, item) => n + (item.task !== null ? 1 : 0) + count(item.blocks), 0)
      if (block.type === 'quote') return sum + count(block.blocks)
      return sum
    }, 0)
  return count(parseMarkdown(markdown))
}

/** A guide's Markdown, as a page. `checklist` makes its checklist items tickable (kept by the page). */
export function Markdown({ text, checklist, options }: { text: string; checklist?: Checklist; options?: MarkdownOptions }) {
  const blocks = useMemo(() => parseMarkdown(text), [text])
  const dir = useMemo(() => direction(text), [text])
  return (
    <div className="esm-md" dir={dir}>
      {render(blocks, { key: 0, task: 0, checklist, dir, options })}
    </div>
  )
}
