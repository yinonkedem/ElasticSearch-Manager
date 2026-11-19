import { BgColorsOutlined, DesktopOutlined, MoonOutlined, SunOutlined, TranslationOutlined } from '@ant-design/icons'
import { Segmented, Tooltip, type MenuProps } from 'antd'

import { LANGUAGE_NAMES, msg, t } from '.'
import { type Choice, type Theme, usePreferences } from './Preferences'
import type { Language } from '.'

/** Portal roles as people read them. */
export const ROLE_LABELS: Record<string, string> = {
  admin: msg('admin'),
  viewer: msg('viewer'),
  developer: msg('developer'),
}

export function roleLabel(role: string): string {
  return ROLE_LABELS[role] ? t(ROLE_LABELS[role]) : role
}

/** "Language" and "Theme" for the user menu; returns the items and what a click on them does. */
export function usePreferenceMenu(): { items: MenuProps['items']; selected: string[]; onClick: (key: string) => boolean } {
  const { languageChoice, themeChoice, chooseLanguage, chooseTheme } = usePreferences()
  const items: MenuProps['items'] = [
    {
      key: 'language',
      icon: <TranslationOutlined />,
      label: t('Language'),
      children: [
        { key: 'language:auto', icon: <DesktopOutlined />, label: t('As in the browser') },
        // Each language in its own name, so anyone can find theirs.
        { key: 'language:he', label: <span lang="he" dir="rtl">{LANGUAGE_NAMES.he}</span> },
        { key: 'language:en', label: <span lang="en" dir="ltr">{LANGUAGE_NAMES.en}</span> },
      ],
    },
    {
      key: 'theme',
      icon: <BgColorsOutlined />,
      label: t('Theme'),
      children: [
        { key: 'theme:auto', icon: <DesktopOutlined />, label: t('As on the computer') },
        { key: 'theme:light', icon: <SunOutlined />, label: t('Light') },
        { key: 'theme:dark', icon: <MoonOutlined />, label: t('Dark') },
      ],
    },
  ]
  const onClick = (key: string) => {
    const [what, value] = key.split(':')
    if (what === 'language') chooseLanguage(value as Choice<Language>)
    else if (what === 'theme') chooseTheme(value as Choice<Theme>)
    else return false
    return true
  }
  return { items, selected: [`language:${languageChoice}`, `theme:${themeChoice}`], onClick }
}

/** The sign-in page's own switches: language, and light or dark. */
export function SignInSwitches() {
  const { language, theme, chooseLanguage, chooseTheme } = usePreferences()
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginTop: 16 }}>
      <Segmented<Language>
        size="small"
        value={language}
        onChange={(value) => chooseLanguage(value)}
        options={[
          { value: 'he', label: <span lang="he">{LANGUAGE_NAMES.he}</span> },
          { value: 'en', label: <span lang="en">{LANGUAGE_NAMES.en}</span> },
        ]}
      />
      <Tooltip title={theme === 'dark' ? t('Light') : t('Dark')}>
        <Segmented<Theme>
          size="small"
          value={theme}
          onChange={(value) => chooseTheme(value)}
          options={[
            { value: 'light', icon: <SunOutlined aria-label={t('Light')} /> },
            { value: 'dark', icon: <MoonOutlined aria-label={t('Dark')} /> },
          ]}
        />
      </Tooltip>
    </div>
  )
}
