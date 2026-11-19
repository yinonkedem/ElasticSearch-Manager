/**
 * Hebrew and English. Texts are written in English in the code, and the English text is the key of its Hebrew
 * translation in he.json (a missing one shows in English; i18n.test.ts keeps the catalog complete).
 *
 * - t('Indices of {name}', { name }): a string in the current language.
 * - tx('Delete {name}?', { name: <b>{name}</b> }): the same, with React nodes as parameters.
 * - msg('Open'): marks a text written at module level (tables of labels); t(LABEL) translates it where it is
 *   shown. Never call t() at module level: it would keep the language the page was loaded in.
 *
 * In Hebrew, text parameters are wrapped in Unicode isolates and translations start with a right-to-left mark,
 * so index names, sizes and patterns keep their order inside right-to-left sentences ("logs-*" never shows as
 * "*-logs"), and a sentence that opens with an English term is still laid out right to left. English words
 * written in a translation that start or end with a symbol ("_source", "@timestamp", "orders-*") are isolated
 * the same way (isolateLatin, as the server does).
 */
import { Fragment, type ReactNode } from 'react'

import he from './he.json'

export type Language = 'en' | 'he'
export const LANGUAGES: readonly Language[] = ['en', 'he']
export const LANGUAGE_NAMES: Record<Language, string> = { en: 'English', he: 'עברית' }

const FSI = '\u2068' // first-strong isolate: the parameter keeps its own direction
const LRI = '\u2066' // left-to-right isolate: numbers with units ("49 KB")
const PDI = '\u2069'
const RLM = '\u200f'
const FIELD = /\{(\w+)\}/g

// A run of words without Hebrew letters (and without {placeholders}), and the brackets that pair in it.
const RUN = /[^\s\u0590-\u05ff{}]+(?: [^\s\u0590-\u05ff{}]+)*/g
const CLOSERS: Record<string, string> = { ')': '(', ']': '[', '>': '<' }
const OPENERS: Record<string, string> = { '(': ')', '[': ']', '<': '>' }
const STRONG = /[A-Za-z0-9]/
const HEBREW = /[\u0590-\u05ff]/

/**
 * English words in a right-to-left translation that start or end with a symbol ("_source", "@timestamp",
 * "orders-*", "ldaps://") kept left to right: the bidi algorithm would show "orders-*" as "*-orders". Words that
 * start and end with letters or digits need nothing; a Hebrew prefix ("ה-index"), sentence punctuation and
 * brackets that open or close around Hebrew stay outside.
 */
export function isolateLatin(text: string): string {
  return text.replace(RUN, (whole: string, start: number) => {
    let run = whole
    let lead = ''
    let head = ''
    let tail = ''
    if (run.startsWith('-') && start > 0 && HEBREW.test(text.charAt(start - 1))) {
      lead = '-'
      run = run.slice(1)
    }
    const last = () => run.charAt(run.length - 1)
    const closes = (c: string) => c in CLOSERS && !run.slice(0, -1).includes(CLOSERS[c] ?? '')
    while (run && ('.,:;!?'.includes(last()) || closes(last()))) {
      tail = last() + tail
      run = run.slice(0, -1)
    }
    const opens = (c: string) => c in OPENERS && !run.slice(1).includes(OPENERS[c] ?? '')
    while (run && opens(run.charAt(0))) {
      head += run.charAt(0)
      run = run.slice(1)
    }
    if (!STRONG.test(run)) return whole
    const endsWell = STRONG.test(last()) || (last() === '%' && /\d/.test(run.charAt(run.length - 2)))
    if (STRONG.test(run.charAt(0)) && endsWell) return whole
    return lead + head + LRI + run + PDI + tail
  })
}

const CATALOGS: Record<Language, Record<string, string>> = {
  en: {},
  he: Object.fromEntries(Object.entries(he as Record<string, string>).map(([key, value]) => [key, isolateLatin(value)])),
}

let current: Language = 'en'

export function language(): Language {
  return current
}

export function isRtl(lang: Language = current): boolean {
  return lang === 'he'
}

/** Switches every later t() call; the preferences provider re-renders the page around it. */
export function setLanguage(lang: Language): void {
  current = lang
}

/** The browser's first language the portal speaks ("he-IL" and the old "iw" are Hebrew), else English. */
export function browserLanguage(): Language {
  const tags = typeof navigator === 'undefined' ? [] : navigator.languages?.length ? navigator.languages : [navigator.language]
  for (const tag of tags) {
    const primary = (tag || '').toLowerCase().split('-')[0]
    if (primary === 'he' || primary === 'iw') return 'he'
    if (primary === 'en') return 'en'
  }
  return 'en'
}

type Params = Record<string, string | number | boolean | null | undefined>

function translated(text: string): string {
  return CATALOGS[current][text] ?? text
}

/** A translated text starts with a right-to-left mark, even when its words stay English ("{count} clusters"). */
function marked(text: string): boolean {
  return isRtl() && text in CATALOGS[current]
}

function param(value: Params[string]): string {
  if (value == null) return ''
  const text = String(value)
  return typeof value === 'string' && isRtl() ? FSI + text + PDI : text
}

/** `text` in the current language, with its {placeholders} filled in. */
export function t(text: string, params?: Params): string {
  const template = translated(text)
  const out = params ? template.replace(FIELD, (whole, key: string) => (key in params ? param(params[key]) : whole)) : template
  return marked(text) ? RLM + out : out
}

/** Like t(), with React nodes (links, tags, code) as parameters. */
export function tx(text: string, params: Record<string, ReactNode>): ReactNode {
  const template = translated(text)
  const parts: ReactNode[] = []
  let last = 0
  for (const match of template.matchAll(FIELD)) {
    const [whole, key] = match as unknown as [string, string]
    parts.push(template.slice(last, match.index))
    const value = key in params ? params[key] : whole
    parts.push(
      <Fragment key={`${key}-${match.index}`}>
        {typeof value === 'string' || typeof value === 'number' ? param(value) : isRtl() ? <bdi>{value}</bdi> : value}
      </Fragment>,
    )
    last = (match.index ?? 0) + whole.length
  }
  parts.push(template.slice(last))
  return (
    <>
      {marked(text) ? RLM : null}
      {parts}
    </>
  )
}

/** Marks a module-level text for translation; translate it with t() where it is shown. */
export function msg(text: string): string {
  return text
}

/** A number with its unit, kept left to right inside right-to-left text ("49 KB", "12 /s"). */
export function ltr(text: string): string {
  return isRtl() ? LRI + text + PDI : text
}

/** Locale for dates and times. */
export function dateLocale(): string {
  return current === 'he' ? 'he-IL' : 'en-GB'
}

/** Choices for a Select or Radio list, labels translated (the lists are written at module level with msg()). */
export function tOptions<T extends { label: string }>(options: readonly T[]): T[] {
  return options.map((option) => ({ ...option, label: t(option.label) }))
}
