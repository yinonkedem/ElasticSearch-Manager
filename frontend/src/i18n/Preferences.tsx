import { useQueryClient } from '@tanstack/react-query'
import { App as AntApp, ConfigProvider, theme as antTheme, type ThemeConfig } from 'antd'
import enUS from 'antd/locale/en_US'
import heIL from 'antd/locale/he_IL'
import { createContext, Fragment, type ReactNode, use, useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { api } from '../api/client'
import { useAuth } from '../auth/AuthContext'
import { setVizMode } from '../theme/viz'
import { browserLanguage, isRtl, type Language, setLanguage } from '.'

export type Theme = 'light' | 'dark'
/** A person's choice: a language or theme, or 'auto' (the browser's language, the computer's light or dark). */
export type Choice<T> = T | 'auto'

interface PreferencesState {
  language: Language
  theme: Theme
  languageChoice: Choice<Language>
  themeChoice: Choice<Theme>
  chooseLanguage: (choice: Choice<Language>) => void
  chooseTheme: (choice: Choice<Theme>) => void
}

const PreferencesContext = createContext<PreferencesState | null>(null)

// The last choice on this browser, so the sign-in page and the first paint already use it (public/boot.js reads
// the same keys). The account keeps the choice for other browsers.
const LANGUAGE_KEY = 'esm.language'
const THEME_KEY = 'esm.theme'

function stored<T extends string>(key: string, allowed: readonly T[]): Choice<T> {
  try {
    const value = window.localStorage.getItem(key)
    return value && (allowed as readonly string[]).includes(value) ? (value as T) : 'auto'
  } catch {
    return 'auto'
  }
}

function store(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value)
  } catch {
    // Private windows and blocked storage: the choice still applies to this page and the account.
  }
}

function systemDark(): MediaQueryList | null {
  return typeof window !== 'undefined' && window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null
}

export const BRAND = '#0b64dd'

export function themeConfig(theme: Theme): ThemeConfig {
  return {
    algorithm: theme === 'dark' ? antTheme.darkAlgorithm : antTheme.defaultAlgorithm,
    token: { colorPrimary: BRAND, borderRadius: 6 },
  }
}

/** The page background, text color and form controls (scrollbars, date inputs) follow the theme. */
function DocumentTheme({ theme }: { theme: Theme }) {
  const { token } = antTheme.useToken()
  useEffect(() => {
    const root = document.documentElement
    root.dataset.theme = theme
    root.style.colorScheme = theme
    document.body.style.background = token.colorBgLayout
    document.body.style.color = token.colorText
  }, [theme, token.colorBgLayout, token.colorText])
  return null
}

export function PreferencesProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const [languageChoice, setLanguageChoice] = useState<Choice<Language>>(() => stored(LANGUAGE_KEY, ['en', 'he']))
  const [themeChoice, setThemeChoice] = useState<Choice<Theme>>(() => stored(THEME_KEY, ['light', 'dark']))
  const [osDark, setOsDark] = useState(() => systemDark()?.matches ?? false)

  useEffect(() => {
    const query = systemDark()
    if (!query) return
    const changed = (event: MediaQueryListEvent) => setOsDark(event.matches)
    query.addEventListener('change', changed)
    return () => query.removeEventListener('change', changed)
  }, [])

  const language: Language = languageChoice === 'auto' ? browserLanguage() : languageChoice
  const theme: Theme = themeChoice === 'auto' ? (osDark ? 'dark' : 'light') : themeChoice
  // Set before the page below renders: every t() call and chart color reads them while rendering.
  setLanguage(language)
  setVizMode(theme)

  useEffect(() => {
    document.documentElement.lang = language
    document.documentElement.dir = isRtl(language) ? 'rtl' : 'ltr'
  }, [language])

  // Sentences the server writes (findings, the timeline) come in the language the page asked for: ask again.
  const shownLanguage = useRef(language)
  useEffect(() => {
    if (shownLanguage.current !== language) {
      shownLanguage.current = language
      void queryClient.invalidateQueries()
    }
  }, [language, queryClient])

  const save = useCallback((next: { language: Choice<Language>; theme: Choice<Theme> }) => {
    void api.PUT('/api/auth/me/preferences', {
      body: {
        language: next.language === 'auto' ? null : next.language,
        theme: next.theme === 'auto' ? null : next.theme,
      },
    })
  }, [])

  // Signing in brings the account's choices. An account without a choice follows the browser and the computer,
  // or takes what the person chose on the sign-in page just now (and keeps it). What an earlier person left on a
  // shared browser does not go into someone else's account.
  const chosenSignedOut = useRef<{ language?: Choice<Language>; theme?: Choice<Theme> }>({})
  const synced = useRef<number | null>(null)
  useEffect(() => {
    if (!user) {
      synced.current = null
      return
    }
    if (synced.current === user.id) return
    synced.current = user.id
    const chosen = chosenSignedOut.current
    chosenSignedOut.current = {}
    const accountLanguage = (user.language ?? null) as Language | null
    const accountTheme = (user.theme ?? null) as Theme | null
    const nextLanguage: Choice<Language> = accountLanguage ?? chosen.language ?? 'auto'
    const nextTheme: Choice<Theme> = accountTheme ?? chosen.theme ?? 'auto'
    setLanguageChoice(nextLanguage)
    setThemeChoice(nextTheme)
    store(LANGUAGE_KEY, nextLanguage)
    store(THEME_KEY, nextTheme)
    if ((accountLanguage === null && nextLanguage !== 'auto') || (accountTheme === null && nextTheme !== 'auto')) {
      save({ language: nextLanguage, theme: nextTheme })
    }
  }, [user, save])

  const chooseLanguage = useCallback(
    (choice: Choice<Language>) => {
      setLanguageChoice(choice)
      store(LANGUAGE_KEY, choice)
      if (user) save({ language: choice, theme: themeChoice })
      else chosenSignedOut.current.language = choice
    },
    [user, themeChoice, save],
  )
  const chooseTheme = useCallback(
    (choice: Choice<Theme>) => {
      setThemeChoice(choice)
      store(THEME_KEY, choice)
      if (user) save({ language: languageChoice, theme: choice })
      else chosenSignedOut.current.theme = choice
    },
    [user, languageChoice, save],
  )

  const value = useMemo<PreferencesState>(
    () => ({ language, theme, languageChoice, themeChoice, chooseLanguage, chooseTheme }),
    [language, theme, languageChoice, themeChoice, chooseLanguage, chooseTheme],
  )

  return (
    <PreferencesContext value={value}>
      <ConfigProvider
        theme={themeConfig(theme)}
        direction={isRtl(language) ? 'rtl' : 'ltr'}
        locale={language === 'he' ? heIL : enUS}
      >
        <DocumentTheme theme={theme} />
        <AntApp>
          {/* A new language or theme renders the whole page again, so every text and color follows it. */}
          <Fragment key={`${language}-${theme}`}>{children}</Fragment>
        </AntApp>
      </ConfigProvider>
    </PreferencesContext>
  )
}

export function usePreferences(): PreferencesState {
  const state = use(PreferencesContext)
  if (!state) throw new Error('usePreferences must be used inside <PreferencesProvider>')
  return state
}
