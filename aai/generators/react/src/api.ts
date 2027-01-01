import type { Ask, Problem } from './types'

/** The server refused a request. `fields` says for each field why. */
export class Refusal extends Error {
  constructor(readonly status: number, readonly code: string, message: string, readonly fields: Record<string, string> = {}, readonly reasons: string[] = [], readonly arabic = '', readonly problems: Problem[] = []) {
    super(message)
  }
}

let expired = () => {}
/** What to do when the session has ended. */
export function onExpired(job: () => void) {
  expired = job
}

let rights = ''
let changed = () => {}
/** What to do when an administrator has changed the rights of the roles: the menu and the buttons of this page are old. */
export function onRights(job: () => void) {
  changed = job
}

export async function api<T>(method: string, path: string, body?: unknown, key?: string): Promise<T> {
  // The session is in a cookie that scripts cannot read; the extra header proves that the request comes from this page.
  const headers: Record<string, string> = { 'X-Requested-With': 'app', Accept: 'application/json', 'X-Language': document.documentElement.lang }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (key) headers['Idempotency-Key'] = key
  let answer: Response
  try {
    answer = await fetch(`/api/${path}`, { method, headers, credentials: 'same-origin', body: body === undefined ? undefined : JSON.stringify(body) })
  } catch {
    throw new Refusal(0, 'offline', 'The server does not answer.')
  }
  const now = answer.headers?.get('X-Rights') ?? ''
  const other = now !== '' && rights !== '' && now !== rights
  if (now !== '') rights = now
  if (other && path !== 'meta') changed()
  const data = await answer.json().catch(() => ({}))
  if (answer.ok) return data as T
  const error = data.error ?? {}
  if (answer.status === 401 && error.code === 'session') expired()
  throw new Refusal(answer.status, error.code ?? 'server', error.message ?? 'The server could not do this.', error.fields ?? {}, error.reasons ?? [], error.message_ar ?? '', error.problems ?? [])
}

export function query(values: Record<string, string>): string {
  const text = new URLSearchParams(Object.entries(values).filter(([, v]) => v !== '')).toString()
  return text && `?${text}`
}

export const asked = (ask: Partial<Ask>): string => query({
  filter: ask.filter?.length ? JSON.stringify(ask.filter) : '', behind: ask.behind ? JSON.stringify(ask.behind) : '', q: ask.q ?? '', sort: ask.sort ?? '', dir: ask.dir ?? '',
  page: ask.page ? String(ask.page) : '', size: ask.size ? String(ask.size) : '',
})

/** One key for one intention, so a second click or a repeated request does nothing twice. */
export const intention = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('')
