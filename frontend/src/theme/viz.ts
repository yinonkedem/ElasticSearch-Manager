/**
 * Chart colors, for the light and the dark theme. Validated with the dataviz palette validator (all pairs):
 * light against the white card surface, dark against Ant Design's dark card surface (#141414). Lightness band,
 * chroma, colorblind (CVD) separation, normal-vision floor and contrast all PASS for the three series slots in
 * both themes (light slot 3 is below 3:1, so multi-series charts carry direct labels and a table view).
 *
 * INK and SERIES change in place when the theme changes (setVizMode); the page re-renders around it, so read
 * them while rendering, never copy them at module level.
 */
// surface: the card the chart sits on (rings around dots); tooltip: the hover box.
type Ink = { primary: string; secondary: string; muted: string; grid: string; baseline: string; surface: string; tooltip: string }
type Series = [string, string, string]

const LIGHT_INK: Ink = {
  primary: '#0b0b0b',
  secondary: '#52514e',
  muted: '#898781',
  grid: '#e1e0d9',
  baseline: '#c3c2b7',
  surface: '#ffffff',
  tooltip: '#ffffff',
}
const DARK_INK: Ink = {
  primary: '#ffffff',
  secondary: '#c3c2b7',
  muted: '#898781',
  grid: '#2c2c2a',
  baseline: '#383835',
  surface: '#141414',
  tooltip: '#1f1f1f',
}
const LIGHT_SERIES: Series = ['#2a78d6', '#eb6834', '#1baf7a']
const DARK_SERIES: Series = ['#3987e5', '#d95926', '#199e70']

export const INK: Ink = { ...LIGHT_INK }

/** Categorical series colors, always assigned in this order (never by rank). */
export const SERIES: Series = [...LIGHT_SERIES]

/** Reserved for state (healthy / warning / critical), the same in both themes. Never used as a series color. */
export const STATUS = {
  good: '#0ca30c',
  warning: '#fab219',
  serious: '#ec835a',
  critical: '#d03b3b',
} as const

export function setVizMode(mode: 'light' | 'dark'): void {
  Object.assign(INK, mode === 'dark' ? DARK_INK : LIGHT_INK)
  SERIES.splice(0, SERIES.length, ...(mode === 'dark' ? DARK_SERIES : LIGHT_SERIES))
}
