/**
 * A runbook as one file to take away: its Markdown with this environment's values filled in (or as in git), and
 * the scripts and files it uses after it, in full.
 */
import { joined, substitute } from './variables'

const FENCE = /^([ \t]*)(`{3,}|~{3,})([^\n]*)\n([\s\S]*?)\n\1\2[ \t]*$/gm

/** The code blocks of a Markdown text with the values filled in; the text around them stays as written. */
export function fillCodeBlocks(markdown: string, values: Readonly<Record<string, string>>, arrays: ReadonlySet<string>): string {
  return markdown.replace(FENCE, (_all, indent: string, fence: string, info: string, code: string) => {
    return `${indent}${fence}${info}\n${joined(substitute(code, values, arrays))}\n${indent}${fence}`
  })
}

/** A fence longer than any run of backticks in the text, so a file that holds ``` stays in one block. */
export function fenceFor(text: string): string {
  const longest = Math.max(2, ...[...text.matchAll(/`+/g)].map((m) => m[0].length))
  return '`'.repeat(longest + 1)
}

export interface ExportedFile {
  relative: string
  language: string
  summary: string
  content: string
}

/** The runbook as a single Markdown file: its title, a few lines on where it comes from, its text, its files. */
export function runbookMarkdown(input: {
  title: string
  about: readonly [string, string][]
  body: string
  files: readonly ExportedFile[]
  filesHeading: string
}): string {
  const out = [`# ${input.title}`, '', ...input.about.map(([label, value]) => `- **${label}:** ${value}`), '', input.body.trim(), '']
  if (input.files.length) {
    out.push(`## ${input.filesHeading}`, '')
    for (const f of input.files) {
      const fence = fenceFor(f.content)
      out.push(`### ${f.relative}`, '')
      if (f.summary) out.push(f.summary, '')
      out.push(`${fence}${f.language === 'text' ? '' : f.language}`, f.content.replace(/\n$/, ''), fence, '')
    }
  }
  return `${out.join('\n').replace(/\n{3,}/g, '\n\n').trim()}\n`
}

/** A file name from a title: letters, digits and dashes (Hebrew letters stay). */
export function fileName(title: string, extension: string): string {
  const base = title
    .normalize('NFKC')
    .replace(/[^\p{L}\p{N}]+/gu, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 80)
  return `${base || 'runbook'}.${extension}`
}
