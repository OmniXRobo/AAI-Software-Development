import { holds } from './layout'
import type { Condition, Entity, Field, Labels, Meta, Value, Values } from './types'

/* The server of the preview. It answers like the real back ends, from sample records in memory, so the whole user interface works
   before anything is generated. It keeps the rights, the dependent lists, the checks of values, the calculations and the steps of a
   workflow. It does not run business rules, chains of approvals and files: those need the real application. */

interface FullField extends Field {
  read_roles: string[]; write_roles: string[]; choices: Condition[]; sort: string; descending: boolean; unique: boolean; given: boolean
  compute: null | { op: 'multiply' | 'add' | 'subtract'; fields: string[] }; rollup: null | { entity: string; link: string; field: string | null; fn: 'sum' | 'count' }
}
interface FullStep extends Labels { from: string[]; to: string; roles: string[]; comment: boolean; approvals: boolean }
interface FullEntity extends Omit<Entity, 'fields' | 'can' | 'workflow'> {
  fields: Record<string, FullField>; access: Record<'create' | 'read' | 'update' | 'delete', string[]>; locked_states: string[]
  workflow: null | { states: Record<string, Labels & { final: boolean; hours: number }>; transitions: Record<string, FullStep> }
}
export interface Definition extends Omit<Meta, 'person' | 'roles' | 'entities' | 'reports'> {
  roles: Record<string, Labels & { includes: string[] }>; entities: Record<string, FullEntity>
  reports: Record<string, Labels & { entity: string; group_by: string; measure: string; field: string; where: Condition[]; roles: string[]; chart: 'bar' | 'table' | 'figure'; dashboard: boolean }>
}
interface Kept { id: number; version: number; state: string; at: string; by: string; values: Values; history: { at: string; actor: string; action: string; from: string; to: string; comment: string }[]; log: unknown[] }

class No extends Error {
  constructor(readonly status: number, readonly code: string, readonly fields: Record<string, string> = {}, message = code, readonly reasons: string[] = []) {
    super(message)
  }
}

const NAMES: [string, string][] = [['Noura Saif', 'نورة سيف'], ['Omar Aziz', 'عمر عزيز'], ['Layla Hassan', 'ليلى حسن'], ['Yousef Rashid', 'يوسف راشد'], ['Huda Karim', 'هدى كريم'], ['Salem Nasser', 'سالم ناصر'], ['Maryam Adel', 'مريم عادل'], ['Tariq Fares', 'طارق فارس']]
const COUNT = 8

export function server(app: Definition, role: string, language: string) {
  const roles = role ? (app.roles[role]?.includes ?? [role]) : Object.keys(app.roles)
  const has = (names: string[]) => names.includes('*') || names.some(r => roles.includes(r))
  const readable = (f: FullField) => has(f.read_roles)
  const writable = (f: FullField) => !f.given && has(f.write_roles) && readable(f)
  const now = () => new Date().toISOString().slice(0, 19)
  const data: Record<string, Kept[]> = {}
  const views: Record<string, { id: number; name: string; settings: unknown }[]> = {}
  const one = (name: string) => (Object.hasOwn(app.entities, name) ? app.entities[name]! : (() => { throw new No(404, 'not_found') })())
  const number = (e: FullEntity, r: Kept) => (e.number ? `${e.number}-2026-${String(r.id).padStart(5, '0')}` : '')
  const named = (name: string, id: Value): string => {
    const e = one(name), r = data[name]?.find(x => x.id === id)
    return r ? [number(e, r), ...e.title.map(n => (e.fields[n] && readable(e.fields[n]) ? String(r.values[n] ?? '') : ''))].filter(Boolean).join(' ') || `#${id}` : ''
  }

  // --- sample records -------------------------------------------------------------------------------------------------------
  const day = (i: number, k: number) => new Date(Date.UTC(2026, 0, 12 + i * 23 + k * 5)).toISOString().slice(0, 10)
  function sample(name: string, e: FullEntity, n: string, f: FullField, i: number, k: number, so: Values): Value {
    if (f.type === 'reference') {
      const fits = (data[f.to] ?? []).filter(r => Object.entries(f.filter_by).every(([p, link]) => r.values[link] === so[p]) && f.choices.every(c => c.field === 'sys_state' || holds(c, r.values[c.field])))
      return fits.length ? fits[(i * 3 + k) % fits.length]!.id : null
    }
    if (f.values.length) return f.values[(i + k) % f.values.length]!.value
    if (f.type === 'boolean') return f.default ?? (i + k) % 3 === 0
    if (f.type === 'date') return day(i, k)
    if (f.type === 'datetime') return `${day(i, k)}T0${5 + (i % 4)}:30:00`
    const least = Number(f.min ?? 0), most = f.max === null ? Infinity : Number(f.max)
    if (f.type === 'integer') return Math.min(most, Math.max(least, 1 + ((i * 7 + k * 3) % 28)))
    if (f.type === 'decimal') return Math.min(most, Math.max(least, 120 + ((i * 1375 + k * 410) % 9000))).toFixed(f.scale)
    const person = NAMES[(i + k) % NAMES.length]!, arabic = language === 'ar' && !/^[\x20-\x7e]*$/.test(e.label_ar)
    const words = f.format === 'email' ? `${person[0].split(' ')[0]!.toLowerCase()}@example.com` : f.format === 'phone' ? `+971 50 000 0${String(100 + i)}`
      : f.format === 'url' ? 'https://example.com' : /(^|_)(full_)?name$/.test(n) && /employee|person|applicant|customer|guest|patient|student|driver|contact|member|staff|user/.test(name) ? person[arabic ? 1 : 0]
        : /(^|_)(code|no|number|licence|passport|plate|iban|account|reference|sku|barcode)(_|$)/.test(n) ? `${n.slice(0, 2).toUpperCase()}-${1000 + i * 37 + k}`
          : e.title.includes(n) ? `${arabic ? e.label_ar : e.label} ${i + 1}` : `${arabic ? f.label_ar : f.label} ${i + 1}`
    const text = f.min !== null && words.length < least ? words.padEnd(least, 'x') : words
    return f.length ? text.slice(0, f.length) : text
  }
  const worked = (e: FullEntity, values: Values) => {
    for (let i = 0; i < 4; i++) {
      for (const [n, f] of Object.entries(e.fields)) {
        if (!f.compute) continue
        const parts = f.compute.fields.map(p => values[p])
        const { op } = f.compute
        values[n] = parts.some(p => p === null || p === undefined) ? null
          : parts.map(Number).reduce((a, b) => (op === 'multiply' ? a * b : op === 'add' ? a + b : a - b)).toFixed(f.type === 'integer' ? 0 : f.scale)
        if (f.type === 'integer' && values[n] !== null) values[n] = Number(values[n])
      }
    }
  }
  const total = () => {
    for (const [name, e] of Object.entries(app.entities)) {
      for (const [n, f] of Object.entries(e.fields)) {
        const { rollup } = f
        if (!rollup) continue
        for (const r of data[name]!) {
          const lines = data[rollup.entity]!.filter(l => l.values[rollup.link] === r.id)
          const sum = rollup.fn === 'count' ? lines.length : lines.reduce((a, l) => a + Number(l.values[rollup.field!] ?? 0), 0)
          r.values[n] = f.type === 'integer' ? sum : sum.toFixed(f.scale)
        }
      }
      for (const r of data[name]!) worked(e, r.values)
    }
  }
  const make = (name: string) => {
    if (data[name]) return
    const e = one(name)
    data[name] = []
    for (const f of Object.values(e.fields)) if (f.type === 'reference' && f.to !== name && app.entities[f.to]) make(f.to)
    for (let i = 0; i < COUNT; i++) {
      const values: Values = {}
      Object.entries(e.fields).forEach(([n, f], k) => { values[n] = f.compute || f.rollup || f.to === name ? null : sample(name, e, n, f, i, k, values) })
      worked(e, values)
      const states = Object.keys(e.workflow?.states ?? {})
      const state = states[i % Math.max(1, states.length)] ?? '', at = `${day(i, 1)}T08:15:00`, who = NAMES[i % NAMES.length]![0].split(' ')[0]!.toLowerCase()
      data[name]!.push({ id: i + 1, version: 1, state, at, by: who, values, history: state ? [{ at, actor: who, action: 'start', from: '', to: state, comment: '' }] : [], log: [{ at, username: who, action: 'create', changes: {} }] })
    }
  }
  Object.keys(app.entities).forEach(make)
  total()

  // --- answers ---------------------------------------------------------------------------------------------------------------
  const see = (name: string) => {
    const e = one(name)
    if (!has(e.access.read)) throw new No(403, 'forbidden')
    return data[name]!
  }
  const value = (r: Kept, n: string): Value => (n === 'sys_state' ? r.state : n === 'sys_updated_at' ? r.at : n === 'id' || n === 'sys_number' ? r.id : r.values[n] ?? null)
  const fits = (r: Kept, c: Condition) => (c.op === 'contains' ? String(value(r, c.field) ?? '').toLowerCase().includes(String(c.value).toLowerCase()) : holds(c, value(r, c.field)) && !(c.op === '!=' && value(r, c.field) === null))
  const order = (rows: Kept[], by: string, down: boolean) => [...rows].sort((a, b) => {
    const x = value(a, by), y = value(b, by), n = Number(x) - Number(y)
    const d = x === null || y === null ? Number(y === null) - Number(x === null) : Number.isNaN(n) ? String(x).localeCompare(String(y)) : n
    return (d || a.id - b.id) * (down ? -1 : 1)
  })
  const row = (name: string, r: Kept) => {
    const e = one(name), seen = Object.entries(e.fields).filter(([, f]) => readable(f))
    return {
      id: r.id, version: r.version, number: number(e, r), state: r.state, updated_at: r.at, updated_by: r.by, reverses: null, values: Object.fromEntries(seen.map(([n]) => [n, r.values[n] ?? null])),
      labels: Object.fromEntries(seen.filter(([n, f]) => f.type === 'reference' && r.values[n] !== null && data[f.to]).map(([n, f]) => [n, named(f.to, r.values[n]!)])),
    }
  }
  const closed = (e: FullEntity, r: Kept) => e.locked_states.includes(r.state)
  const steps = (e: FullEntity, r: Kept) => Object.entries(e.workflow?.transitions ?? {}).filter(([, t]) => t.from.includes(r.state) && has(t.roles)).map(([a]) => a)
  const detail = (name: string, r: Kept) => {
    const e = one(name)
    return { ...row(name, r), can: { update: has(e.access.update) && !closed(e, r), delete: has(e.access.delete) && !closed(e, r), actions: steps(e, r), reverse: false }, pending: null, history: r.history }
  }
  const find = (name: string, id: string) => see(name).find(r => r.id === Number(id)) ?? (() => { throw new No(404, 'not_found') })()

  function wrong(f: FullField, v: Value): string {
    if (v === null) return f.required ? 'required' : ''
    if (f.values.length && !f.values.some(x => String(x.value) === String(v))) return 'not_allowed'
    if (f.type === 'text') return f.length && String(v).length > f.length ? 'too_long' : f.min !== null && String(v).length < Number(f.min) ? 'too_short' : ''
    if (f.type === 'integer' || f.type === 'decimal') {
      if (!(f.type === 'integer' ? /^-?\d+$/ : /^-?\d+(\.\d+)?$/).test(String(v)) || (String(v).split('.')[1]?.length ?? 0) > f.scale) return 'invalid'
      return f.min !== null && Number(v) < Number(f.min) ? 'too_small' : f.max !== null && Number(v) > Number(f.max) ? 'too_large' : ''
    }
    return ''
  }
  function checked(name: string, input: Values, old: Kept | null): Values {
    const e = one(name), errors: Record<string, string> = {}
    const values: Values = old ? { ...old.values } : Object.fromEntries(Object.entries(e.fields).map(([n, f]) => [n, f.default ?? null]))
    for (const [n, v] of Object.entries(input)) {
      const f = e.fields[n]
      if (!f || !writable(f)) errors[n] = f ? 'not_permitted' : 'unknown'
      else values[n] = f.type === 'integer' && /^-?\d+$/.test(String(v)) ? Number(v) : v === '' ? null : v
    }
    for (const [n, f] of Object.entries(e.fields)) {
      if (f.given || errors[n]) continue
      const v = values[n] ?? null, code = wrong(f, v)
      if (code) errors[n] = code
      else if (f.type === 'reference' && v !== null) {
        const target = data[f.to]?.find(r => r.id === v)
        if (!target || (old?.values[n] !== v && !f.choices.every(c => fits(target, c)))) errors[n] = 'not_found'
        else if (Object.entries(f.filter_by).some(([p, link]) => target.values[link] !== values[p])) errors[n] = 'dependent'
      }
      if (f.unique && v !== null && data[name]!.some(r => r !== old && r.values[n] === v)) errors[n] = 'duplicate'
    }
    if (Object.keys(errors).length) throw new No(422, 'validation', errors)
    worked(e, values)
    return values
  }
  const touch = (r: Kept, action: string, changes: Record<string, [Value, Value]>) => {
    Object.assign(r, { version: r.version + 1, at: now(), by: 'preview' })
    r.log.unshift({ at: r.at, username: 'preview', action, changes })
  }
  const report = (key: string) => {
    const r = app.reports[key]
    if (!r || !has(r.roles)) throw new No(404, 'not_found')
    const e = one(r.entity), rows = see(r.entity).filter(x => r.where.every(c => fits(x, c)))
    const measure = (part: Kept[]) => {
      const all = part.map(x => Number(x.values[r.field] ?? 0)), sum = all.reduce((a, b) => a + b, 0)
      return String(Math.round({ count: part.length, sum, average: all.length ? sum / all.length : 0, minimum: all.length ? Math.min(...all) : 0, maximum: all.length ? Math.max(...all) : 0 }[r.measure]! * 100) / 100)
    }
    if (!r.group_by) return { key, rows: [{ group: null, label: '', value: measure(rows) }] }
    const groups = new Map<Value, Kept[]>()
    for (const x of rows) groups.set(value(x, r.group_by), [...(groups.get(value(x, r.group_by)) ?? []), x])
    const f = e.fields[r.group_by]
    return { key, rows: [...groups].map(([group, part]) => ({ group, label: f?.type === 'reference' ? named(f.to, group) : String(group ?? ''), value: measure(part) })) }
  }

  function meta() {
    const entities = Object.fromEntries(Object.entries(app.entities).filter(([, e]) => has(e.access.read)).map(([name, e]) => {
      const fields = Object.fromEntries(Object.entries(e.fields).filter(([, f]) => readable(f)).map(([n, f]) => [n, { ...f, writable: writable(f) }]))
      const keep = (names: string[]) => names.filter(n => n in fields)
      return [name, {
        ...e, fields, title: keep(e.title), can: Object.fromEntries(Object.entries(e.access).map(([op, names]) => [op, has(names)])),
        screen: { ...e.screen, columns: keep(e.screen.columns), sections: e.screen.sections.map(s => ({ ...s, fields: keep(s.fields) })).filter(s => s.fields.length) },
      }]
    }))
    return {
      name: app.name, name_ar: app.name_ar, languages: app.languages, currency: app.currency, timezone: app.timezone, roles: {}, entities,
      person: { id: 1, username: 'preview', name: role ? app.roles[role]![language === 'ar' ? 'label_ar' : 'label'] : language === 'ar' ? 'معاينة' : 'Preview', admin: false, must_change: false, org: null, roles },
      modules: app.modules.map(m => ({ ...m, entities: m.entities.filter(n => n in entities) })).filter(m => m.entities.length),
      reports: Object.fromEntries(Object.entries(app.reports).filter(([, r]) => has(r.roles) && r.entity in entities)),
    }
  }

  function answer(method: string, path: string, body: Record<string, any>): unknown {
    const at = new URL(path, 'http://preview.invalid'), ask = at.searchParams
    const [first, name = '', id = '', more = '', action = ''] = at.pathname.split('/').filter(Boolean).slice(1).map(decodeURIComponent)
    switch (first) {
      case 'meta': return meta()
      case 'notes': return []
      case 'dashboard': {
        const mine = Object.entries(app.entities).filter(([n, e]) => e.workflow && has(e.access.read) && !e.screen.hidden && data[n])
        return {
          notes: 0, reports: Object.entries(app.reports).filter(([, r]) => r.dashboard && has(r.roles) && has(one(r.entity).access.read)).map(([k]) => report(k)),
          tasks: mine.flatMap(([n, e]) => data[n]!.filter(r => !e.workflow!.states[r.state]!.final && steps(e, r).length).map(r => ({ entity: n, id: r.id, title: named(n, r.id), action: steps(e, r)[0], by: r.by, since: r.at }))).slice(0, 5),
        }
      }
      case 'reports': return report(name)
      case 'views': {
        const all = (views[name] ??= [])
        if (method === 'POST') all.push({ id: all.length + 1, name: String(body['name']), settings: body['settings'] })
        if (method === 'DELETE') views[name] = all.filter(v => String(v.id) !== ask.get('id'))
        return views[name]
      }
      case 'options': {
        const f = one(name).fields[id]
        if (!f || f.type !== 'reference' || !readable(f)) throw new No(404, 'not_found')
        const parents = JSON.parse(ask.get('parents') || '{}') as Values, q = (ask.get('q') ?? '').trim().toLowerCase()
        if (Object.keys(f.filter_by).some(p => parents[p] === null || parents[p] === undefined)) return []
        const rows = (data[f.to] ?? []).filter(r => Object.entries(f.filter_by).every(([p, link]) => r.values[link] === parents[p]) && f.choices.every(c => fits(r, c)) && named(f.to, r.id).toLowerCase().includes(q))
        return order(rows, f.sort || one(f.to).title[0]!, f.descending).slice(0, 100).map(r => ({ id: r.id, label: named(f.to, r.id) }))
      }
      case 'records': break
      default: throw new No(409, 'preview')
    }
    const e = one(name)
    if (!id && method === 'GET') {
      const q = (ask.get('q') ?? '').toLowerCase(), size = Number(ask.get('size') || 25), page = Number(ask.get('page') || 1)
      let rows = see(name).filter(r => (JSON.parse(ask.get('filter') || '[]') as Condition[]).every(c => fits(r, c)))
      if (q) rows = rows.filter(r => [number(e, r), ...Object.entries(e.fields).filter(([, f]) => f.type === 'text' && readable(f)).map(([n]) => String(r.values[n] ?? ''))].some(x => x.toLowerCase().includes(q)))
      rows = order(rows, ask.get('sort') || e.screen.sort || 'id', ask.get('dir') ? ask.get('dir') === 'desc' : e.screen.descending)
      return { items: rows.slice((page - 1) * size, page * size).map(r => row(name, r)), total: rows.length, page, size }
    }
    if (!id && method === 'POST') {
      if (!has(e.access.create)) throw new No(403, 'forbidden')
      const values = checked(name, body['values'], null), state = Object.keys(e.workflow?.states ?? {})[0] ?? '', at = now()
      const r: Kept = { id: 1 + Math.max(0, ...data[name]!.map(x => x.id)), version: 1, state, at, by: 'preview', values, history: state ? [{ at, actor: 'preview', action: 'start', from: '', to: state, comment: '' }] : [], log: [{ at, username: 'preview', action: 'create', changes: {} }] }
      data[name]!.push(r)
      total()
      return detail(name, r)
    }
    if (id === 'import') throw new No(409, 'preview')
    const r = find(name, id)
    if (more === 'audit') return r.log
    if (more === 'files' && method === 'GET') return []
    if (more === 'actions') {
      const t = e.workflow?.transitions[action]
      if (!t || !steps(e, r).includes(action)) throw new No(409, 'wrong_state')
      if (t.comment && !String(body['comment'] ?? '').trim()) throw new No(422, 'comment')
      r.history.push({ at: now(), actor: 'preview', action, from: r.state, to: t.to, comment: String(body['comment'] ?? '') })
      touch(r, action, { sys_state: [r.state, t.to] })
      r.state = t.to
      return detail(name, r)
    }
    if (more) throw new No(409, 'preview')
    if (method === 'PUT') {
      if (!has(e.access.update)) throw new No(403, 'forbidden')
      const values = checked(name, body['values'], r)
      touch(r, 'update', Object.fromEntries(Object.keys(values).filter(n => values[n] !== r.values[n]).map(n => [n, [r.values[n] ?? null, values[n]!]])))
      r.values = values
      total()
    }
    if (method === 'DELETE') {
      if (!has(e.access.delete)) throw new No(403, 'forbidden')
      if (Object.entries(app.entities).some(([n, x]) => Object.entries(x.fields).some(([k, f]) => f.to === name && !f.cascade && data[n]!.some(y => y.values[k] === r.id)))) throw new No(409, 'in_use')
      data[name] = data[name]!.filter(x => x !== r)
      return {}
    }
    return detail(name, r)
  }

  return async (path: string, init: RequestInit = {}): Promise<Response> => {
    try {
      return new Response(JSON.stringify(answer(init.method ?? 'GET', path, init.body ? JSON.parse(String(init.body)) : {})), { status: 200 })
    } catch (e) {
      if (!(e instanceof No)) throw e
      const message = e.code === 'preview' ? (language === 'ar' ? 'هذا متاح في التطبيق المكتمل، وليس في المعاينة.' : 'This works in the finished application, not in the preview.') : e.message
      return new Response(JSON.stringify({ error: { code: e.code, message, fields: e.fields, reasons: e.reasons } }), { status: e.status })
    }
  }
}
