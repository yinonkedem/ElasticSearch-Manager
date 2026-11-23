/**
 * Guides stay Markdown (export, versions, search and the page all read it); the visual editor works on a document
 * of nodes (TipTap's JSON). `markdownToDoc` reads Markdown the way the page shows it (components/Markdown.tsx),
 * `docToMarkdown` writes a document back as Markdown the page shows the same way, and `firstChange` finds the
 * first part of a text that would not come back from the editor looking the same.
 */
import type { JSONContent } from '@tiptap/react'

import {
  type Align,
  type AlertKind,
  type Block,
  type Inline,
  type ListItem,
  BARE_URL,
  parseInline,
  parseMarkdown,
  plainText,
  RULE,
  TABLE_SEPARATOR,
} from '../Markdown'

interface MarkJSON {
  type: string
  attrs?: Record<string, unknown>
}

const ALERT_KINDS: readonly AlertKind[] = ['note', 'tip', 'important', 'warning', 'caution']
const EMPHASIS = { strong: 'bold', em: 'italic', del: 'strike' } as const
const LISTS = new Set(['bulletList', 'orderedList', 'taskList'])

// ------------------------------------------------------------------ Markdown → document

function withMarks(node: JSONContent, marks: MarkJSON[]): JSONContent {
  return marks.length ? { ...node, marks } : node
}

/** A line of inline Markdown as text nodes with marks, pictures and line breaks. */
export function inlineNodes(text: string): JSONContent[] {
  const out: JSONContent[] = []
  const walk = (nodes: Inline[], marks: MarkJSON[]) => {
    for (const node of nodes) {
      switch (node.type) {
        case 'text':
          out.push(withMarks({ type: 'text', text: node.text }, marks))
          break
        case 'break':
          out.push({ type: 'hardBreak' })
          break
        case 'code':
          if (node.text) out.push(withMarks({ type: 'text', text: node.text }, [...marks, { type: 'code' }]))
          break
        case 'image':
          out.push(withMarks({ type: 'image', attrs: { src: node.src, alt: node.alt } }, marks))
          break
        case 'link': // a link inside a link: the inner one counts, as in the page
          walk(node.children, [...marks.filter((m) => m.type !== 'link'), { type: 'link', attrs: { href: node.href } }])
          break
        default: {
          const type = EMPHASIS[node.type]
          walk(node.children, marks.some((m) => m.type === type) ? marks : [...marks, { type }])
        }
      }
    }
  }
  walk(parseInline(text), [])
  return out
}

const filled = (content: JSONContent[]): JSONContent[] => (content.length ? content : [{ type: 'paragraph' }])

function itemContent(item: ListItem): JSONContent[] {
  const content = blockNodes(item.blocks)
  return content[0]?.type === 'paragraph' ? content : [{ type: 'paragraph' }, ...content]
}

/** A list: checklist items and plain items are separate lists in the editor (Markdown joins them again). */
function listNodes(block: Extract<Block, { type: 'list' }>): JSONContent[] {
  const runs: ListItem[][] = []
  for (const item of block.items) {
    const last = runs[runs.length - 1]
    if (last && (last[0]?.task !== null) === (item.task !== null)) last.push(item)
    else runs.push([item])
  }
  let number = block.start
  return runs.map((items): JSONContent => {
    const start = number
    number += items.length
    if (items[0]?.task !== null) {
      return {
        type: 'taskList',
        attrs: block.ordered ? { ordered: true, start } : {},
        content: items.map((item) => ({ type: 'taskItem', attrs: { checked: item.task === true }, content: itemContent(item) })),
      }
    }
    return {
      type: block.ordered ? 'orderedList' : 'bulletList',
      ...(block.ordered ? { attrs: { start } } : {}),
      content: items.map((item) => ({ type: 'listItem', content: itemContent(item) })),
    }
  })
}

function tableNode(block: Extract<Block, { type: 'table' }>): JSONContent {
  const row = (cells: string[], header: boolean): JSONContent => ({
    type: 'tableRow',
    content: block.header.map((_, n) => ({
      type: header ? 'tableHeader' : 'tableCell',
      attrs: { align: block.align[n] ?? null },
      content: [{ type: 'paragraph', content: inlineNodes(cells[n] ?? '') }],
    })),
  })
  return { type: 'table', content: [row(block.header, true), ...block.rows.map((cells) => row(cells, false))] }
}

function blockNodes(blocks: Block[]): JSONContent[] {
  return blocks.flatMap((block): JSONContent[] => {
    switch (block.type) {
      case 'heading':
        return [{ type: 'heading', attrs: { level: block.level }, content: inlineNodes(block.text) }]
      case 'paragraph':
        return [{ type: 'paragraph', content: inlineNodes(block.text) }]
      case 'code':
        return [{ type: 'codeBlock', attrs: { language: block.lang || null }, content: block.text ? [{ type: 'text', text: block.text }] : [] }]
      case 'rule':
        return [{ type: 'horizontalRule' }]
      case 'quote':
        return block.alert
          ? [{ type: 'callout', attrs: { kind: block.alert }, content: filled(blockNodes(block.blocks)) }]
          : [{ type: 'blockquote', content: filled(blockNodes(block.blocks)) }]
      case 'table':
        return [tableNode(block)]
      case 'list':
        return listNodes(block)
      default:
        return []
    }
  })
}

/** A guide's Markdown as the editor's document. */
export function markdownToDoc(markdown: string): JSONContent {
  return { type: 'doc', content: filled(blockNodes(parseMarkdown(markdown))) }
}

// ------------------------------------------------------------------ document → Markdown

const isSpace = (c: string | undefined) => c !== undefined && /\s/.test(c)
const isWord = (c: string | undefined) => c !== undefined && /[\p{L}\p{N}]/u.test(c)

interface InlineContext {
  flat?: boolean // a heading or a table cell: line breaks become spaces
}

/** Text as Markdown that shows it as it is: the signs that would format it are escaped. */
function escapeText(text: string, ctx: InlineContext & { link?: boolean; last?: boolean }): string {
  let out = ''
  for (let i = 0; i < text.length; i += 1) {
    const c = text[i] ?? ''
    const prev = text[i - 1]
    const next = text[i + 1]
    switch (c) {
      case '\\': // C:\temp stays as it is; a "\" that could escape what follows is escaped itself
        out += isWord(next) ? '\\' : '\\\\'
        break
      case '`':
      case '[':
        out += `\\${c}`
        break
      case ']':
        out += ctx.link ? '\\]' : ']'
        break
      case '*': // only a "*" between spaces can never start or end emphasis
        out += isSpace(prev) && isSpace(next) ? '*' : '\\*'
        break
      case '_': // snake_case stays as it is
        out += (isWord(prev) && isWord(next)) || (isSpace(prev) && isSpace(next)) ? '_' : '\\_'
        break
      case '~':
        out += prev === undefined || next === undefined || prev === '~' || next === '~' ? '\\~' : '~'
        break
      case '!': // "!" before a link would make it a picture
        out += next === undefined && !ctx.last ? '\\!' : '!'
        break
      case '<':
        out += /^(https?:\/\/|mailto:)/i.test(text.slice(i + 1)) ? '\\<' : '<'
        break
      default:
        out += c
    }
  }
  return out
}

/** A link's address as Markdown reads it: no spaces or unbalanced brackets. */
function address(url: string): string {
  if (/^[^\s<>()]*(?:\([^\s()]*\)[^\s<>()]*)*$/.test(url)) return url
  return url.replace(/[\s<>()]/g, (c) => `%${c.charCodeAt(0).toString(16).toUpperCase().padStart(2, '0')}`)
}

/** Alternative text of a picture: the page shows it as plain text, so Markdown signs are left out. */
function altText(alt: string): string {
  return plainText(alt.replace(/[[\]`*~\\\n]/g, '')).trim()
}

type MarkName = 'link' | 'bold' | 'italic' | 'strike' | 'code'
const MARKERS: Partial<Record<MarkName, string>> = { bold: '**', strike: '~~' }
// Which marks wrap which: tried in turn until the Markdown reads back the same (bold around italic, or italic
// around bold, when they meet in the middle of a word).
const ORDERS: MarkName[][] = [
  ['link', 'bold', 'italic', 'strike', 'code'],
  ['link', 'italic', 'bold', 'strike', 'code'],
  ['link', 'strike', 'italic', 'bold', 'code'],
]
// Italic is written "_x_" unless a letter touches it ("re*load*ed"); decided once the line is written.
const OPEN_ITALIC = '\u0001'
const CLOSE_ITALIC = '\u0002'

function markOf(node: JSONContent, type: MarkName): MarkJSON | null {
  if (node.type === 'hardBreak' || (type === 'code' && node.type !== 'text')) return null
  return (node.marks as MarkJSON[] | undefined)?.find((m) => m.type === type) ?? null
}

function sameMark(a: MarkJSON | null, b: MarkJSON | null): boolean {
  if (!a || !b) return a === b
  return a.type !== 'link' || a.attrs?.href === b.attrs?.href
}

function codeSpan(text: string): string {
  const longest = Math.max(0, ...(text.match(/`+/g) ?? []).map((run) => run.length))
  const ticks = '`'.repeat(longest + 1)
  // The page drops one space on each side of "` x `": a space keeps a backtick or a spaced text as it is.
  const space = text.startsWith('`') || text.endsWith('`') || /^ .+ $/.test(text) ? ' ' : ''
  return `${ticks}${space}${text}${space}${ticks}`
}

function serialize(nodes: JSONContent[], order: MarkName[], ctx: InlineContext): string {
  const group = (run: JSONContent[], level: number, link: boolean, last: boolean): string => {
    const type = order[level]
    if (!type) {
      return run
        .map((node, n) => {
          if (node.type === 'hardBreak') return ctx.flat ? ' ' : '\n'
          if (node.type === 'image') {
            const src = String(node.attrs?.src ?? '')
            return `![${altText(String(node.attrs?.alt ?? ''))}](${address(src)})`
          }
          return escapeText(node.text ?? '', { ...ctx, link, last: last && n === run.length - 1 })
        })
        .join('')
    }
    const pieces: { mark: MarkJSON | null; nodes: JSONContent[] }[] = []
    for (const node of run) {
      const mark = markOf(node, type)
      const piece = pieces[pieces.length - 1]
      if (piece && sameMark(piece.mark, mark)) piece.nodes.push(node)
      else pieces.push({ mark, nodes: [node] })
    }
    let out = ''
    pieces.forEach((piece, n) => {
      const final = last && n === pieces.length - 1
      if (!piece.mark) {
        out += group(piece.nodes, level + 1, link, final)
        return
      }
      if (type === 'code') {
        out += codeSpan(piece.nodes.map((node) => node.text ?? '').join(''))
        return
      }
      if (type === 'link') {
        const href = String(piece.mark.attrs?.href ?? '')
        const text = piece.nodes.every((node) => node.type === 'text' && (node.marks?.length ?? 0) === 1)
          ? piece.nodes.map((node) => node.text ?? '').join('')
          : null
        if (text !== null && text === href && /^(https?:\/\/|mailto:)\S+$/i.test(href)) {
          // A web address shown as itself: bare when nothing around it would join it, otherwise <address>.
          const before = out.slice(-1)
          const following = pieces[n + 1]?.nodes[0]
          const rest = !following
            ? ''
            : following.type === 'hardBreak'
              ? '\n'
              : following.type === 'text' && !following.marks?.length
                ? escapeText(following.text ?? '', ctx)
                : null
          const bare = rest !== null && (before === '' || /[\s(]/.test(before)) && BARE_URL.exec(href + rest)?.[0] === href
          if (bare || !/[<>]/.test(href)) {
            out += bare ? href : `<${href}>`
            return
          }
        }
        out += `[${group(piece.nodes, level + 1, true, false)}](${address(href)})`
        return
      }
      const inner = group(piece.nodes, level + 1, link, false)
      const core = inner.trim()
      if (!core) {
        out += inner
        return
      }
      const lead = inner.slice(0, inner.length - inner.trimStart().length)
      const trail = inner.slice(inner.trimEnd().length)
      const [open, close] = type === 'italic' ? [OPEN_ITALIC, CLOSE_ITALIC] : [MARKERS[type] ?? '', MARKERS[type] ?? '']
      out += `${lead}${open}${core}${close}${trail}`
    })
    return out
  }
  const text = group(nodes, 0, false, true)
  // "_x_" where no letter touches it, "*x*" inside a word.
  let result = ''
  const opens: number[] = []
  const chars = [...text]
  const kinds: string[] = []
  chars.forEach((c, n) => {
    if (c === OPEN_ITALIC) opens.push(n)
    if (c === CLOSE_ITALIC) {
      const at = opens.pop() ?? n
      const inWord = isWord(chars[at - 1]) || isWord(chars[n + 1])
      kinds[at] = inWord ? '*' : '_'
      kinds[n] = inWord ? '*' : '_'
    }
  })
  chars.forEach((c, n) => {
    result += c === OPEN_ITALIC || c === CLOSE_ITALIC ? (kinds[n] ?? '*') : c
  })
  return result
}

const FORMATS = new Set(['bold', 'italic', 'strike'])

/** Text, pictures and marks as one flat list, to compare what two texts show (bold spaces look like spaces). */
function segments(nodes: JSONContent[]): unknown[] {
  const out: { text?: string; image?: string; alt?: string; br?: true; marks: string }[] = []
  const add = (text: string, marks: string[]) => {
    if (!text) return
    const key = marks.join(' ')
    const last = out[out.length - 1]
    if (last && last.text !== undefined && last.marks === key) last.text += text
    else out.push({ text, marks: key })
  }
  for (const node of nodes) {
    const marks = ((node.marks as MarkJSON[] | undefined) ?? [])
      .map((m) => (m.type === 'link' ? `link:${String(m.attrs?.href ?? '')}` : m.type))
      .sort()
    if (node.type === 'text') {
      const text = node.text ?? ''
      const plain = marks.filter((m) => !FORMATS.has(m))
      const core = text.trim()
      const lead = text.slice(0, text.length - text.trimStart().length)
      add(core ? lead : text, plain)
      add(core, marks)
      add(core ? text.slice(text.trimEnd().length) : '', plain)
    } else if (node.type === 'image') {
      out.push({ image: String(node.attrs?.src ?? ''), alt: String(node.attrs?.alt ?? ''), marks: marks.join(' ') })
    } else if (node.type === 'hardBreak') {
      out.push({ br: true, marks: '' })
    }
  }
  return out
}

/** Inline content as Markdown, written so the page reads it back the same. */
function inlineMarkdown(nodes: JSONContent[], ctx: InlineContext = {}): string {
  const content = ctx.flat ? nodes.map((node) => (node.type === 'hardBreak' ? { type: 'text', text: ' ' } : node)) : nodes
  const wanted = JSON.stringify(segments(content))
  let first: string | null = null
  for (const order of ORDERS) {
    const md = serialize(content, order, ctx)
    first ??= md
    if (JSON.stringify(segments(inlineNodes(md))) === wanted) return md
  }
  return first ?? ''
}

/** A line that would start a block (heading, quote, list, rule, table) is escaped to stay text. */
function escapeLineStart(line: string, next: string | undefined): string {
  let out = line
  if (/^#{1,6}(\s|$)/.test(out) || out.startsWith('>') || /^[-+*](\s|$)/.test(out) || RULE.test(out)) out = `\\${out}`
  else if (/^\d{1,9}[.)](\s|$)/.test(out)) out = out.replace(/^(\d+)([.)])/, '$1\\$2')
  if (next !== undefined && out.includes('|') && TABLE_SEPARATOR.test(next) && next.includes('-')) {
    out = out.replace(/(?<!\\)\|/g, '\\|')
  }
  return out
}

function paragraphMarkdown(nodes: JSONContent[]): string {
  const lines = inlineMarkdown(nodes)
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean)
  return lines.map((line, n) => escapeLineStart(line, lines[n + 1])).join('\n')
}

function textOf(node: JSONContent): string {
  return node.text ?? (node.content ?? []).map(textOf).join('')
}

function listMarkdown(node: JSONContent): string {
  const task = node.type === 'taskList'
  const ordered = node.type === 'orderedList' || (task && node.attrs?.ordered === true)
  const items = node.content ?? []
  const loose = items.some((item) => (item.content ?? []).filter((child) => !LISTS.has(child.type ?? '')).length > 1)
  let number = Number(node.attrs?.start ?? 1)
  return items
    .map((item) => {
      const marker = ordered ? `${number++}.` : '-'
      const [first, ...rest] = item.content ?? []
      let body = first?.type === 'paragraph' ? paragraphMarkdown(first.content ?? []) : (first && blockMarkdown(first)) || ''
      for (const child of rest) {
        const md = blockMarkdown(child)
        if (md !== null) body += (LISTS.has(child.type ?? '') ? '\n' : '\n\n') + md
      }
      const lines = body.split('\n')
      const box = task ? (item.attrs?.checked ? '[x]' : '[ ]') : ''
      const head = [marker, box, lines[0]].filter(Boolean).join(' ')
      const pad = ' '.repeat(marker.length + 1)
      return [head, ...lines.slice(1).map((line) => (line ? pad + line : ''))].join('\n')
    })
    .join(loose ? '\n\n' : '\n')
}

function tableMarkdown(node: JSONContent): string {
  const rows = (node.content ?? []).map((row) =>
    (row.content ?? []).flatMap((cell) => {
      // The page splits a row at "|" before it reads the cells: every "|" in a cell is escaped, in code too.
      const text = (cell.content ?? [])
        .map((block) => (block.type === 'paragraph' || block.type === 'heading' ? inlineMarkdown(block.content ?? [], { flat: true }) : escapeText(textOf(block), {})))
        .map((text) => text.trim())
        .filter(Boolean)
        .join(' ')
        .replaceAll('|', '\\|')
      const span = Math.max(1, Number(cell.attrs?.colspan ?? 1))
      return [{ text, align: (cell.attrs?.align ?? null) as Align }, ...Array.from({ length: span - 1 }, () => ({ text: '', align: null as Align }))]
    }),
  )
  const header = rows[0] ?? []
  const width = Math.max(1, header.length)
  const line = (cells: { text: string }[]) => `| ${Array.from({ length: width }, (_, n) => cells[n]?.text ?? '').join(' | ')} |`
  const rule = { left: ':---', right: '---:', center: ':---:' } as const
  const separator = `| ${Array.from({ length: width }, (_, n) => {
    const align = header[n]?.align
    return align ? rule[align] : '---'
  }).join(' | ')} |`
  return [line(header), separator, ...rows.slice(1).map(line)].join('\n')
}

function blockMarkdown(node: JSONContent): string | null {
  switch (node.type) {
    case 'paragraph':
      return paragraphMarkdown(node.content ?? []) || null
    case 'heading': {
      const level = Math.min(6, Math.max(1, Number(node.attrs?.level) || 2))
      // A heading that ends with "#" keeps it ("C #"): Markdown would take it for the heading's closing signs.
      const text = inlineMarkdown(node.content ?? [], { flat: true }).trim().replace(/(\s)(#+)$/, '$1\\$2')
      return text ? `${'#'.repeat(level)} ${text}` : '#'.repeat(level)
    }
    case 'codeBlock': {
      const text = textOf(node)
      const language = String(node.attrs?.language ?? '').replace(/[\s`]/g, '')
      const fence = '`'.repeat(Math.max(2, ...(text.match(/`{3,}/g) ?? []).map((run) => run.length)) + 1)
      return `${fence}${language}\n${text}\n${fence}`
    }
    case 'horizontalRule':
      return '---'
    case 'blockquote':
    case 'callout': {
      const inner = blocksMarkdown(node.content ?? [])
      const kind = ALERT_KINDS.includes(node.attrs?.kind as AlertKind) ? (node.attrs?.kind as AlertKind) : 'note'
      const text = node.type === 'callout' ? [`[!${kind.toUpperCase()}]`, inner].filter(Boolean).join('\n') : inner
      return text
        .split('\n')
        .map((line) => (line ? `> ${line}` : '>'))
        .join('\n')
    }
    case 'bulletList':
    case 'orderedList':
    case 'taskList':
      return listMarkdown(node)
    case 'table':
      return tableMarkdown(node)
    default: {
      const text = escapeText(textOf(node), {}).trim()
      return text ? escapeLineStart(text, undefined) : null
    }
  }
}

function blocksMarkdown(nodes: JSONContent[]): string {
  return nodes
    .map(blockMarkdown)
    .filter((md): md is string => md !== null)
    .join('\n\n')
}

/** The editor's document as a guide's Markdown. */
export function docToMarkdown(doc: JSONContent): string {
  const text = blocksMarkdown(doc.content ?? [])
  return text ? `${text}\n` : ''
}

// ------------------------------------------------------------------ what the editor keeps

function shape(block: Block): unknown {
  switch (block.type) {
    case 'heading':
      return ['h', block.level, segments(inlineNodes(block.text))]
    case 'paragraph':
      return ['p', segments(inlineNodes(block.text))]
    case 'code':
      return ['code', block.lang, block.text]
    case 'rule':
      return ['hr']
    case 'quote':
      return ['quote', block.alert, block.blocks.map(shape)]
    case 'table':
      return [
        'table',
        block.header.map((_, n) => block.align[n] ?? null),
        [block.header, ...block.rows].map((row) => block.header.map((_, n) => segments(inlineNodes(row[n] ?? '')))),
      ]
    case 'list':
      return ['list', block.ordered, block.start, block.items.map((item) => [item.task, item.blocks.map(shape)])]
    default:
      return null
  }
}

function summary(block: Block): string {
  switch (block.type) {
    case 'heading':
    case 'paragraph':
      return plainText(block.text)
    case 'code':
      return block.text.split('\n')[0] ?? ''
    case 'quote':
      return block.blocks[0] ? summary(block.blocks[0]) : ''
    case 'table':
      return block.header.map(plainText).join(' | ')
    case 'list':
      return block.items[0]?.blocks[0] ? summary(block.items[0].blocks[0]) : ''
    default:
      return '---'
  }
}

/**
 * The first part of a text that the editor would write back differently (its words, shortened), or null when the
 * whole text comes back from the editor showing the same.
 */
export function firstChange(markdown: string): string | null {
  const before = parseMarkdown(markdown)
  const after = parseMarkdown(docToMarkdown(markdownToDoc(markdown)))
  for (let n = 0; n < Math.max(before.length, after.length); n += 1) {
    const a = before[n]
    const b = after[n]
    if (!a || !b || JSON.stringify(shape(a)) !== JSON.stringify(shape(b))) {
      const words = (a ? summary(a) : '').replace(/\s+/g, ' ').trim()
      return words.length > 80 ? `${words.slice(0, 79)}…` : words || '…'
    }
  }
  return null
}
