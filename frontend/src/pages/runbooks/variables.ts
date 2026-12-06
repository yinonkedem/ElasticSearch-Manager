/**
 * The runbooks' variables in their commands: `export HARBOR=harbor.example.local  # comment` takes the value
 * filled in, and so do `${HARBOR}` and `$HARBOR`. Variables left empty stay as they are written, so the commands
 * still work in a shell where they are set. The list of variables given to `envsubst` is never filled in (it
 * names the variables, it does not use them). A `NAME=value` line at the start of a line (as in an env.sh that
 * the scripts load themselves) is filled in like an export line. A bash array, `ES_IPS=(10.0.0.11 10.0.0.12)`, is
 * filled in from its words, space-separated.
 */
import type { CodeSegment } from '../../components/Markdown'

const EXPORT = /^(\s*export\s+|)([A-Za-z_][A-Za-z0-9_]*)=(.*)$/
const REFERENCE = /\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)(?![A-Za-z0-9_])/g
const PLAIN = /^[A-Za-z0-9_@%+=:,./-]+$/

/** A value as the shell reads it: as it is when it is plain, in single quotes otherwise. */
export function shellQuote(value: string): string {
  return PLAIN.test(value) ? value : `'${value.replace(/'/g, `'\\''`)}'`
}

/** A bash array of the words: `(10.0.0.11 10.0.0.12 'a b')`. */
export function shellArray(words: string): string {
  return `(${words.split(/\s+/).filter(Boolean).map(shellQuote).join(' ')})`
}

/** Where the value of an assignment ends: at its `# comment`, or at a space (`NAME=value command`); quotes,
 * $( ) and arrays are minded. */
export function valueEnd(raw: string): number {
  let quote: string | null = null
  let depth = 0
  for (let i = 0; i < raw.length; i += 1) {
    const c = raw[i]
    if (quote) {
      if (c === quote) quote = null
    } else if (c === "'" || c === '"') quote = c
    else if (c === '(') depth += 1
    else if (c === ')') depth -= 1
    else if ((c === ' ' || c === '\t') && depth <= 0) return i
    else if (c === '#' && i === 0) return 0
  }
  return raw.trimEnd().length
}

function push(out: CodeSegment[], text: string, filled = false) {
  if (!text) return
  const last = out[out.length - 1]
  if (last && !last.filled && !filled) last.text += text
  else out.push(filled ? { text, filled } : { text })
}

/** A text with the values filled in; the filled parts are marked. `arrays` names the bash arrays: their
 * assignments are filled in, `$NAME` is left as written. */
export function substitute(
  text: string,
  values: Readonly<Record<string, string>>,
  arrays: ReadonlySet<string> = new Set(),
): CodeSegment[] {
  const out: CodeSegment[] = []
  const lines = text.split('\n')
  lines.forEach((line, n) => {
    const exported = EXPORT.exec(line)
    const name = exported?.[2]
    const value = name ? values[name] : undefined
    if (exported && name && value !== undefined) {
      const raw = exported[3] ?? ''
      const end = valueEnd(raw)
      const quoted = arrays.has(name) ? shellArray(value) : shellQuote(value)
      let rest = raw.slice(end)
      const gap = /^[ \t]+(?=#)/.exec(rest)
      if (gap) rest = ' '.repeat(Math.max(1, gap[0].length + end - quoted.length)) + rest.slice(gap[0].length) // the comments stay in line
      push(out, `${exported[1]}${name}=`)
      push(out, quoted, true)
      push(out, rest)
    } else if (/\benvsubst\b/.test(line)) {
      push(out, line)
    } else {
      let at = 0
      for (const match of line.matchAll(REFERENCE)) {
        const ref = match[1] ?? match[2] ?? ''
        const filled = values[ref]
        if (filled === undefined || arrays.has(ref)) continue
        push(out, line.slice(at, match.index))
        push(out, filled, true)
        at = (match.index ?? 0) + match[0].length
      }
      push(out, line.slice(at))
    }
    if (n < lines.length - 1) push(out, '\n')
  })
  return out
}

export function joined(segments: CodeSegment[]): string {
  return segments.map((s) => s.text).join('')
}

export interface VariableLike {
  name: string
  example: string
  comment: string
  group: string
  computed: boolean
  secret: boolean
  array?: boolean
  value?: string | null
}

/** An env.sh with every variable: the value filled in, or the example from git; passwords left to the shell. */
export function envFile(variables: readonly VariableLike[], heading: string): string {
  const lines = [`# ${heading}`, '# Load it in each new shell:  . ./env.sh', '']
  let group: string | null = null
  for (const v of variables) {
    if (v.group !== group) {
      if (group !== null) lines.push('')
      lines.push(`# --- ${v.group} ---`)
      group = v.group
    }
    const comment = v.comment ? `   # ${v.comment}` : ''
    if (v.secret && !v.computed) {
      lines.push(`# export ${v.name}=...${comment || '   # a password: type it in the shell'}`)
    } else if (v.computed) {
      lines.push(`export ${v.name}=${v.example}${comment}`)
    } else {
      const value = v.value || v.example
      lines.push(`export ${v.name}=${v.array ? shellArray(value) : shellQuote(value)}${comment}`)
    }
  }
  return `${lines.join('\n')}\n`
}

/** Saves a text as a file in the browser (nothing goes through the server). */
export function download(name: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
