import { useSyncExternalStore } from 'react'

// The address of the page is the only place that remembers where a person is, so back, forward and bookmarks work.
const listeners = new Set<() => void>()
let guard: () => boolean = () => true

const changed = () => listeners.forEach(tell => tell())
let last = location.pathname + location.search
window.addEventListener('popstate', () => {
  if (guard()) {
    guard = () => true
    last = location.pathname + location.search
    changed()
  } else {
    history.pushState(null, '', last)
  }
})

export function useRoute(): URL {
  const at = useSyncExternalStore(tell => {
    listeners.add(tell)
    return () => listeners.delete(tell)
  }, () => location.href)
  return new URL(at)
}

/** Open another page. `replace` for a change within the page, such as the next page of a table. */
export function go(path: string, replace = false) {
  if (!replace && !guard()) return
  if (!replace) guard = () => true
  history[replace ? 'replaceState' : 'pushState'](null, '', path)
  last = location.pathname + location.search
  changed()
}

/** Asks before a page is left with changes that are not saved. */
export function holdPage(ask: (() => boolean) | null) {
  guard = ask ?? (() => true)
}
