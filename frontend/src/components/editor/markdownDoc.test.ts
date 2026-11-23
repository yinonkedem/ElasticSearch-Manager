import type { JSONContent } from '@tiptap/react'
import { describe, expect, it } from 'vitest'

import { ARTICLES } from '../../help/articles'
import { parseMarkdown } from '../Markdown'
import { docToMarkdown, firstChange, markdownToDoc } from './markdownDoc'

const RUNBOOK = `# Send logs with Logstash

Ask for a **firewall** rule first, then create the pipeline in *Kibana*.

1. Open the FW from the Logstash servers to port \`9200\`
2. Create the pipeline:

   \`\`\`json
   PUT _logstash/pipeline/orders
   { "pipeline": "input {}" }
   \`\`\`

3. Check it

> [!WARNING]
> Never use the **elastic** user.

| Port | Why |
|-----:|:----|
| 9200 | HTTPS |

- [x] FW ticket opened
- [ ] Pipeline created

![the rule](/api/guides/images/4)
`

const roundTrip = (markdown: string) => docToMarkdown(markdownToDoc(markdown))
const paragraph = (...content: JSONContent[]): JSONContent => ({ type: 'doc', content: [{ type: 'paragraph', content }] })
const text = (value: string, ...marks: string[]): JSONContent =>
  marks.length ? { type: 'text', text: value, marks: marks.map((type) => ({ type })) } : { type: 'text', text: value }

describe('the visual editor and Markdown', () => {
  it('keeps a runbook: steps with code, notes, tables, checklists and pictures', () => {
    expect(firstChange(RUNBOOK)).toBeNull()
    const once = roundTrip(RUNBOOK)
    expect(roundTrip(once)).toBe(once)
    expect(once).toContain('> [!WARNING]\n> Never use the **elastic** user.')
    expect(once).toContain('| Port | Why |\n| ---: | :--- |\n| 9200 | HTTPS |')
    expect(once).toContain('2. Create the pipeline:\n\n   ```json\n   PUT _logstash/pipeline/orders')
    expect(once).toContain('- [x] FW ticket opened\n- [ ] Pipeline created')
  })

  it('reads the parts of a guide as editor nodes', () => {
    const doc = markdownToDoc(RUNBOOK)
    expect(doc.content?.map((node) => node.type)).toEqual([
      'heading', 'paragraph', 'orderedList', 'callout', 'table', 'taskList', 'paragraph',
    ])
    expect(doc.content?.[3]?.attrs).toEqual({ kind: 'warning' })
    expect(doc.content?.[6]?.content?.[0]).toEqual({ type: 'image', attrs: { src: '/api/guides/images/4', alt: 'the rule' } })
  })

  it('keeps every help article as it is', () => {
    expect(ARTICLES.length).toBeGreaterThan(40)
    for (const article of ARTICLES) {
      expect({ article: `${article.slug}.${article.language}`, change: firstChange(article.body) }).toEqual({
        article: `${article.slug}.${article.language}`,
        change: null,
      })
      const once = roundTrip(article.body)
      expect(roundTrip(once)).toBe(once)
    }
  })

  it('keeps the new guide template: empty steps and an empty note', () => {
    const template = '## Before you start\n\n- [ ]\n\n## Steps\n\n1.\n\n> [!NOTE]\n>\n'
    expect(firstChange(template)).toBeNull()
    expect(roundTrip(template)).toBe('## Before you start\n\n- [ ]\n\n## Steps\n\n1.\n\n> [!NOTE]\n')
  })

  it('escapes what would format text that only looks like Markdown', () => {
    const doc: JSONContent = {
      type: 'doc',
      content: [
        { type: 'paragraph', content: [text('# not a heading')] },
        { type: 'paragraph', content: [text('1. not a step')] },
        { type: 'paragraph', content: [text('- not a list'), { type: 'hardBreak' }, text('> not a quote')] },
        { type: 'paragraph', content: [text('5 * 3 = 15, a*b, event_ingested, _source, ~5 GB, [x], `tick`, \\ and C:\\temp')] },
        { type: 'paragraph', content: [text('---')] },
        { type: 'paragraph', content: [text('See <https://x.example> and the end!')] },
        { type: 'heading', attrs: { level: 2 }, content: [text('C #')] },
        {
          type: 'table',
          content: [
            { type: 'tableRow', content: [{ type: 'tableHeader', content: [{ type: 'paragraph', content: [text('a | b')] }] }] },
            { type: 'tableRow', content: [{ type: 'tableCell', content: [{ type: 'paragraph', content: [text('x')] }] }] },
          ],
        },
      ],
    }
    const markdown = docToMarkdown(doc)
    const back = markdownToDoc(markdown)
    expect(back).toEqual({
      type: 'doc',
      content: [
        { type: 'paragraph', content: [text('# not a heading')] },
        { type: 'paragraph', content: [text('1. not a step')] },
        { type: 'paragraph', content: [text('- not a list'), { type: 'hardBreak' }, text('> not a quote')] },
        { type: 'paragraph', content: [text('5 * 3 = 15, a*b, event_ingested, _source, ~5 GB, [x], `tick`, \\ and C:\\temp')] },
        { type: 'paragraph', content: [text('---')] },
        { type: 'paragraph', content: [text('See <https://x.example> and the end!')] },
        { type: 'heading', attrs: { level: 2 }, content: [text('C #')] },
        {
          type: 'table',
          content: [
            { type: 'tableRow', content: [{ type: 'tableHeader', attrs: { align: null }, content: [{ type: 'paragraph', content: [text('a | b')] }] }] },
            { type: 'tableRow', content: [{ type: 'tableCell', attrs: { align: null }, content: [{ type: 'paragraph', content: [text('x')] }] }] },
          ],
        },
      ],
    })
    expect(markdown).toContain('event_ingested') // snake_case stays readable
  })

  it('writes bold, italic, code and links so the page shows them the same, also inside words', () => {
    const cases: JSONContent[] = [
      paragraph(text('bold and italic', 'bold', 'italic')),
      paragraph(text('re'), text('load', 'italic'), text('ed')),
      paragraph(text('a', 'bold'), text('b', 'bold', 'italic')),
      paragraph(text('Elastic', 'bold'), text('search')),
      paragraph(text('a'), text(' spaced ', 'bold'), text('out')),
      paragraph(text('a `tick` inside', 'code')),
      paragraph(text('struck', 'strike'), text(' and '), text('code', 'code', 'bold')),
      paragraph({ type: 'text', text: 'the docs', marks: [{ type: 'link', attrs: { href: 'https://example.com/a_(b)' } }] }),
      paragraph(text('see '), { type: 'text', text: 'https://kibana.local/app', marks: [{ type: 'link', attrs: { href: 'https://kibana.local/app' } }] }, text('.')),
      paragraph({ type: 'text', text: 'https://kibana.local', marks: [{ type: 'link', attrs: { href: 'https://kibana.local' } }] }, text('x', 'bold')),
      paragraph(text('Look!'), { type: 'text', text: 'here', marks: [{ type: 'link', attrs: { href: '/guides/x' } }] }),
      paragraph({ type: 'image', attrs: { src: '/api/guides/images/7', alt: 'a [b] *c*' } }),
    ]
    for (const doc of cases) {
      const markdown = docToMarkdown(doc)
      const back = markdownToDoc(markdown)
      // The same text, pieces and marks (marks in any order, spaces outside bold).
      const flat = (d: JSONContent) =>
        JSON.stringify(
          (d.content?.[0]?.content ?? []).flatMap((node) =>
            node.type === 'text'
              ? [...(node.text ?? '')].map((c) => [c, c.trim() ? (node.marks ?? []).map((m) => JSON.stringify(m)).sort() : []])
              : [[node.type, node.attrs?.src]],
          ),
        )
      expect({ markdown, same: flat(back) }).toEqual({ markdown, same: flat(doc) })
    }
    expect(docToMarkdown(cases[0] as JSONContent)).toBe('**_bold and italic_**\n')
    expect(docToMarkdown(cases[1] as JSONContent)).toBe('re*load*ed\n')
    expect(docToMarkdown(cases[8] as JSONContent)).toBe('see https://kibana.local/app.\n')
    // Markdown has no spaces in link addresses: written as %20, the same address for the browser.
    expect(docToMarkdown(paragraph({ type: 'text', text: 'with space', marks: [{ type: 'link', attrs: { href: '/guides/a b' } }] }))).toBe(
      '[with space](/guides/a%20b)\n',
    )
  })

  it('keeps lists: mixed checklists, numbered checklists, nesting, numbers that start later', () => {
    const lists = [
      '- [ ] first\n- plain\n- [x] done',
      '1. [ ] step one\n2. [x] step two',
      '3. three\n4. four\n   - inner\n   - inner 2\n5. five',
      '- a\n\n  second paragraph\n- b',
      '- quote inside:\n\n  > [!TIP]\n  > tip text',
      '10. ten\n    ```\n    code\n    ```\n11. eleven',
    ]
    for (const markdown of lists) {
      expect({ markdown, change: firstChange(markdown) }).toEqual({ markdown, change: null })
      const once = roundTrip(markdown)
      expect(roundTrip(once)).toBe(once)
    }
    expect(roundTrip('1. [ ] step one\n2. [x] step two')).toBe('1. [ ] step one\n2. [x] step two\n')
  })

  it('reads back what it wrote: random texts of Markdown signs, links, pictures, lists and tables', () => {
    const pieces = [
      'a', 'word', ' ', '*', '**', '_', '__', '~~', '~', '`', '``', '[', ']', '(', ')', '/x', 'https://k.io/p', '<', '>',
      '#', '-', '1.', '|', '\\', '!', '\n', 'snake_case', 'שלום', '.', ',', ':', '](/y)', '![p](/api/guides/images/1)',
      '\n\n', '> ', '- [ ] ', '| a | b |\n|---|---|\n',
    ]
    let seed = 42 // the same texts on every run
    const next = (n: number) => {
      seed = (seed * 1103515245 + 12345) % 2147483648
      return seed % n
    }
    for (let i = 0; i < 3000; i += 1) {
      let markdown = ''
      for (let j = 0, length = 1 + next(14); j < length; j += 1) markdown += pieces[next(pieces.length)]
      const written = roundTrip(markdown)
      expect({ markdown, written, change: firstChange(written) }).toEqual({ markdown, written, change: null })
    }
  })

  it('names the first part the editor would write differently', () => {
    expect(firstChange('Fine text\n\n![outside](https://evil.example/a.png)')).toBeNull()
    expect(firstChange('See https://k.io/a>b now')).toBeNull() // a web address stays bare
    // In italics it becomes a link written in full, where ">" must be %3E.
    expect(firstChange('Fine text\n\n*see https://k.io/a>b*')).toBe('see https://k.io/a>b')
    expect(parseMarkdown(docToMarkdown(markdownToDoc('# Title\n\nText')))).toHaveLength(2)
  })
})
