/**
 * Chart colors. Validated with the dataviz palette validator (light mode, white card surface, all pairs):
 * lightness band, chroma, colorblind (CVD) separation and normal-vision floor all PASS for the three
 * series slots. Slot 3 is below 3:1 contrast, so multi-series charts carry direct labels and a table view.
 */
export const INK = {
  primary: '#0b0b0b',
  secondary: '#52514e',
  muted: '#898781',
  grid: '#e1e0d9',
  baseline: '#c3c2b7',
} as const

/** Categorical series colors, always assigned in this order (never by rank). */
export const SERIES = ['#2a78d6', '#eb6834', '#1baf7a'] as const

/** Reserved for state (healthy / warning / critical). Never used as a series color. */
export const STATUS = {
  good: '#0ca30c',
  warning: '#fab219',
  serious: '#ec835a',
  critical: '#d03b3b',
} as const
