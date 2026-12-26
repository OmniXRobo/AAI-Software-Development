import { useSyncExternalStore } from 'react'

// Takes the place of route.ts in the preview: a closed frame may not change its address, so the address is kept here.
const listeners = new Set<() => void>()
let guard: () => boolean = () => true
const seen: string[] = [String((window as unknown as { PREVIEW: { path?: string } }).PREVIEW.path || '/')]

const changed = () => {
  parent.postMessage({ preview: 'path', path: seen.at(-1) }, '*')
  listeners.forEach(tell => tell())
}
window.addEventListener('message', e => {
  if (e.source !== parent || e.data?.preview !== 'back' || seen.length < 2 || !guard()) return
  guard = () => true
  seen.pop()
  changed()
})

export function useRoute(): URL {
  const at = useSyncExternalStore(tell => {
    listeners.add(tell)
    return () => listeners.delete(tell)
  }, () => seen.at(-1)!)
  return new URL(at, 'http://preview.invalid')
}

export function go(path: string, replace = false) {
  if (!replace && !guard()) return
  if (!replace) guard = () => true
  const next = new URL(path, new URL(seen.at(-1)!, 'http://preview.invalid'))
  if (replace) seen.pop()
  seen.push(next.pathname + next.search)
  changed()
}

export function holdPage(ask: (() => boolean) | null) {
  guard = ask ?? (() => true)
}
