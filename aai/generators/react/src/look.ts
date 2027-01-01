import type { Language, Theme } from './types'

// What the design system decided for this application (docs/DESIGN_SYSTEM.md). The colours are in theme.css.
export const look = {{LOOK}} as { navigation: 'side' | 'top'; theme: Theme; icon: string; name_ar: string }
export const THEMES: Theme[] = ['light', 'dark', 'premium']

const TONES: [string, RegExp][] = [
{{TONES}}
]

/** The colour of a state by its name. The name always stands beside the colour. */
export function tone(state: string, final = false): string {
  const words = state.toLowerCase().replaceAll('_', ' ')
  return TONES.find(([, known]) => known.test(words))?.[0] ?? (final ? 'info' : '')
}

const ICONS: [string, RegExp][] = [
{{ICONS}}
]

/** The drawing for a table or a page, by the words of its name. */
export function iconOf(name: string): string {
  const words = name.toLowerCase().replaceAll('_', ' ')
  return ICONS.find(([, known]) => known.test(words))?.[0] ?? 'folder'
}

function remembered(key: string): string {
  try {
    return localStorage.getItem(key) ?? ''
  } catch {
    return '' // the browser forbids it; then the choice holds until the page is closed
  }
}

export function remember(key: string, value: string) {
  try {
    localStorage.setItem(key, value)
  } catch { /* see above */ }
}

export const language = (): Language | '' => (['en', 'ar'] as const).find(l => l === remembered('language')) ?? ''
export const isClosed = (group: string, otherwise = false) => ((was => (was ? was === 'closed' : otherwise))(remembered(`menu.${group}`)))
export const setClosed = (group: string, closed: boolean) => remember(`menu.${group}`, closed ? 'closed' : 'open')

/** The choice of the person, then what the computer asks for, then what the design system says. */
export function firstTheme(): Theme {
  const own = THEMES.find(t => t === remembered('theme'))
  return own ?? (look.theme === 'light' && window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : look.theme)
}
document.documentElement.dataset.theme = firstTheme() // before the first drawing, so nothing flashes
