import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, intention, query, Refusal } from './api'
import { dependents, Input } from './inputs'
import { Failure, Head, Icon, Labelled, Link, Loaded, useLoaded, useWork } from './parts'
import { go, holdPage } from './route'
import { localTime, useApp, type Text } from './text'
import { recordTitle } from './grid'
import type { Composing, Detail, Entity, LineKind, Linked, Meta, Page, Problem, Value, Values } from './types'

/** A line of the page: a leg, a stop, a driver. `key` stays the same while it moves up or down. */
interface Node { key: string; id?: number; version?: number; values: Values; labels: Record<string, string>; free?: boolean; lines: Record<string, Node[]> }
interface Sent { id?: number; version?: number; values: Values; lines: Record<string, Sent[]> }
interface Stored { id: number; version: number; values: Values; labels: Record<string, string>; lines: Record<string, Stored[]> }
interface Trial { problems: Problem[]; record: Detail | null }

/** What the assistant understood so far, for the next new page. */
export interface Given { values: Values; labels: Record<string, string>; lines: Record<string, Given[]> }
export const given: { now: Given | null } = { now: null }
let problemsNow: Problem[] = []
export const shownProblems = () => problemsNow

const empty = (v: unknown) => v === null || v === undefined || v === ''
const first = (e: Entity, fields: string[]): Values => Object.fromEntries(fields.map(n => [n, e.fields[n]?.default ?? null]))
const fresh = (meta: Meta, k: LineKind): Node => ({ key: intention(), values: first(meta.entities[k.entity]!, k.fields), labels: {}, lines: Object.fromEntries(k.lines.map(x => [x.entity, []])) })
const read = (s: Stored): Node => ({ key: intention(), id: s.id, version: s.version, values: s.values, labels: s.labels, lines: Object.fromEntries(Object.entries(s.lines).map(([n, all]) => [n, all.map(read)])) })

/** A line with the values of the assistant; what it does not know starts as usual. */
function filled(meta: Meta, k: LineKind, g: Given): Node {
  const plain = fresh(meta, k)
  return { ...plain, values: { ...plain.values, ...g.values }, labels: g.labels, lines: Object.fromEntries(k.lines.map(x => [x.entity, (g.lines[x.entity] ?? []).map(y => filled(meta, x, y))])) }
}

/** The totals of a record that its lines give, such as the first departure and the last arrival. The server works them out again. */
function totals(e: Entity, node: Node): Values {
  const found: Values = {}
  for (const [n, f] of Object.entries(e.fields)) {
    const r = f.rollup
    if (!r || !node.lines[r.entity]) continue
    const all = node.lines[r.entity]!.map(l => l.values[r.field ?? ''] ?? null).filter(v => !empty(v))
    found[n] = r.fn === 'count' ? node.lines[r.entity]!.length : r.fn === 'sum' ? all.reduce<number>((a, b) => a + Number(b), 0) : all.length ? [...all].map(String).sort()[r.fn === 'min' ? 0 : all.length - 1]! : null
  }
  return found
}

/** One line for each line of the chosen record, such as each leg of a trip, with the values that are known already. */
async function begun(meta: Meta, text: Text, k: LineKind, id: number): Promise<Given[]> {
  const e = meta.entities[k.each!.entity]
  if (!e) return []
  const got = await api<Page>('GET', `records/${k.each!.entity}${query({ filter: JSON.stringify([{ field: k.each!.link, op: '=', value: id }]), size: '100', sort: e.screen.sort, dir: 'asc' })}`)
  return Promise.all(got.items.map(async r => ({
    values: Object.fromEntries(Object.entries(k.each!.values).map(([n, of]) => [n, of === 'id' ? r.id : r.values[of] ?? null])),
    labels: Object.fromEntries(Object.entries(k.each!.values).map(([n, of]) => [n, of === 'id' ? recordTitle(e, r, text) : r.labels[of] ?? ''])),
    lines: Object.fromEntries(await Promise.all(k.lines.filter(x => x.each).map(async x => {
      const from = k.each!.values[x.each!.of]
      const up = from === 'id' ? r.id : Number(from && r.values[from])
      return [x.entity, up ? await begun(meta, text, x, up) : []] as const
    }))),
  })))
}

/** What follows from two times while somebody writes: the minutes between them, and the day. */
function worked(e: Entity, values: Values, text: Text): Values {
  const found: Values = {}
  for (const [n, f] of Object.entries(e.fields)) {
    const [a, b] = (f.compute?.fields ?? []).map(x => values[x])
    if (f.compute?.op === 'minutes' && a && b) found[n] = Math.floor((Date.parse(`${b}Z`) - Date.parse(`${a}Z`)) / 60000)
    if (f.compute?.op === 'day' && a) found[n] = localTime(String(a), text.timezone).slice(0, 10)
  }
  return found
}

/** What the next line begins with: the origin of a leg is the destination of the leg before it. */
function followed(kind: LineKind, lines: Node[]): Node[] {
  return lines.map((l, i) => {
    const before = lines[i - 1]
    if (!before || l.free || !Object.keys(kind.follow).length) return l
    const from = Object.entries(kind.follow)
    if (from.every(([to, of]) => (l.values[to] ?? null) === (before.values[of] ?? null) && (empty(l.values[to]) || l.labels[to] === before.labels[of]))) return l
    return { ...l, values: { ...l.values, ...Object.fromEntries(from.map(([to, of]) => [to, before.values[of] ?? null])) }, labels: { ...l.labels, ...Object.fromEntries(from.map(([to, of]) => [to, before.labels[of] ?? ''])) } }
  })
}

/** Keeps every chain of lines together after a change. */
function chained(kinds: LineKind[], node: Node): Node {
  return { ...node, lines: Object.fromEntries(Object.entries(node.lines).map(([n, all]) => {
    const kind = kinds.find(k => k.entity === n)
    return [n, kind ? followed(kind, all).map(l => chained(kind.lines, l)) : all]
  })) }
}

/** One page for a record with all its lines and their lines. While somebody writes, the server tries it and says everything that is wrong, each at its place; nothing is saved before the button. */
export function ComposePage({ entity, id, at }: { entity: string; id?: number; at: URL }) {
  const { meta, text } = useApp()
  const page = meta.compose![entity]!
  const e = meta.entities[entity]!
  const fields = page.parts.flatMap(p => p.fields ?? [])
  const kinds = page.parts.flatMap(p => (p.lines && meta.entities[p.lines.entity] ? [p.lines] : []))
  const title = text.language === 'ar' ? page.title_ar : page.title
  const [asked] = useState(() => { // once: a page that is opened later starts empty
    const now = at.searchParams.has('filled') ? given.now : null
    given.now = null
    return now
  })
  const [of, above] = [at.searchParams.get('of') ?? '', Number(at.searchParams.get('id'))]
  const old = useLoaded(async (): Promise<{ record: Detail | null; lines: Record<string, Stored[]>; known: Given | null }> => {
    if (id) return { ...await api<{ record: Detail; lines: Record<string, Stored[]> }>('GET', `compose/${entity}/${id}`), known: null }
    const target = e.fields[of]?.type === 'reference' && above ? meta.entities[e.fields[of]!.to] : undefined
    if (!target) return { record: null, lines: {}, known: asked }
    const up = await api<Detail>('GET', `records/${e.fields[of]!.to}/${above}`)
    const lines = await Promise.all(kinds.filter(k => k.each?.of === of).map(async k => [k.entity, await begun(meta, text, k, above)] as const))
    return { record: null, lines: {}, known: { values: { [of]: above }, labels: { [of]: recordTitle(target, up, text) }, lines: Object.fromEntries(lines) } }
  }, `${id ?? 'new'} ${of} ${above}`)
  return (
    <Loaded of={old}>{({ record, lines, known }) => {
      const start: Node = record ? { key: 'top', id: record.id, version: record.version, values: record.values, labels: record.labels, lines: Object.fromEntries(Object.entries(lines).map(([n, all]) => [n, all.map(read)])) }
        : { key: 'top', values: { ...first(e, fields), ...known?.values }, labels: known?.labels ?? {}, lines: Object.fromEntries(kinds.map(k => [k.entity, known?.lines[k.entity]?.map(g => filled(meta, k, g)) ?? Array.from({ length: k.minimum }, () => fresh(meta, k))])) }
      for (const k of kinds) { // an origin that somebody chose differently before stays as it is
        start.lines[k.entity] = (start.lines[k.entity] ?? []).map((l, i, all) => (i && l.id && Object.entries(k.follow).some(([to, of]) => l.values[to] !== all[i - 1]!.values[of]) ? { ...l, free: true } : l))
      }
      return (
        <>
          <Head title={record ? `${title}: ${record.number}` : title} crumbs={[['/', text.say('home')], [`/e/${entity}`, text.plural(e)]]} note={text.say('compose_note')} />
          {record && !record.can.update ? <div className="banner warn"><Icon name="lock" /><div>{text.say('no_change')} <Link to={`/e/${entity}/${record.id}`}>{text.say('open_record')}</Link></div></div>
            : <Composer entity={entity} page={page} kinds={kinds} start={start} record={record} begun={Boolean(known)} />}
        </>
      )
    }}</Loaded>
  )
}

const WAIT = 700

function Composer({ entity, page, kinds, start, record, begun: filledIn }: { entity: string; page: Composing; kinds: LineKind[]; start: Node; record: Detail | null; begun: boolean }) {
  const { meta, text, tell } = useApp()
  const e = meta.entities[entity]!
  const [node, setNode] = useState(start)
  const [touched, setTouched] = useState(filledIn)
  const [missing, setMissing] = useState(false) // from the first try to save on, what is empty is marked
  const [trial, setTrial] = useState<Trial | null>(null)
  const [trying, setTrying] = useState(false)
  const [key, setKey] = useState(intention)
  const work = useWork()
  const box = useRef<HTMLFormElement>(null)
  const change = (next: Node) => {
    setNode(chained(kinds, next))
    setTouched(true)
    setKey(intention())
  }
  const counted = { ...totals(e, node), ...worked(e, { ...node.values, ...totals(e, node) }, text) }
  useEffect(() => {
    holdPage(touched ? () => confirm(text.say('leave_sure')) : null)
    const ask = (x: BeforeUnloadEvent) => touched && x.preventDefault()
    window.addEventListener('beforeunload', ask)
    return () => {
      window.removeEventListener('beforeunload', ask)
      holdPage(null)
    }
  }, [touched, text])
  const top = { ...node.values, ...counted, id: node.id ?? null }
  const choose = (n: string, v: Value, label?: string) => {
    const next = changed(e, node, n, v, label)
    change(next)
    for (const k of kinds.filter(x => x.each?.of === n && v && !(node.lines[x.entity] ?? []).some(l => l.id))) {
      void begun(meta, text, k, Number(v)).then(all => setNode(now => (now.values[n] === v ? { ...now, lines: { ...now.lines, [k.entity]: all.map(g => filled(meta, k, g)) } } : now)), () => {})
    }
  }
  const own = page.parts.flatMap(p => p.fields ?? [])
  const sent = useMemo(() => {
    const plain = (of: Entity, l: Node, fields: string[]): Values => Object.fromEntries(fields.filter(n => of.fields[n]?.writable && (l.id || !empty(l.values[n]))).map(n => [n, empty(l.values[n]) ? null : l.values[n]!]))
    const line = (k: LineKind, l: Node): Sent => ({ ...(l.id ? { id: l.id, version: l.version } : {}), values: plain(meta.entities[k.entity]!, l, k.fields), lines: Object.fromEntries(k.lines.map(x => [x.entity, (l.lines[x.entity] ?? []).map(y => line(x, y))])) })
    return { ...(node.id ? { id: node.id, version: node.version } : {}), values: plain(e, node, own), lines: Object.fromEntries(kinds.map(k => [k.entity, (node.lines[k.entity] ?? []).map(l => line(k, l))])) }
  }, [node])
  const holes = useMemo(() => {
    const found: Record<string, string[]> = {}
    const look = (of: Entity, l: Node, fields: string[], place: string) => {
      const none = fields.filter(n => of.fields[n]?.required && of.fields[n]!.writable && empty(l.values[n]))
      if (none.length) found[place] = none
    }
    const walk = (k: LineKind, l: Node, place: string) => {
      look(meta.entities[k.entity]!, l, k.fields, place)
      for (const x of k.lines) (l.lines[x.entity] ?? []).forEach((y, i) => walk(x, y, `${place}.${x.entity}.${i}`))
    }
    look(e, node, own, '')
    for (const k of kinds) (node.lines[k.entity] ?? []).forEach((l, i) => walk(k, l, `${k.entity}.${i}`))
    return found
  }, [node])
  const whole = Object.keys(holes).length === 0
  useEffect(() => { // everything is there: ask the server what it thinks about it
    setTrial(null)
    if (!whole || (!touched && !record)) return
    let wanted = true
    const wait = setTimeout(() => {
      setTrying(true)
      api<Trial>('POST', `compose/${entity}`, { ...sent, step: page.step, try: true }).then(got => wanted && setTrial(got), () => {}).finally(() => wanted && setTrying(false))
    }, WAIT)
    return () => {
      wanted = false
      setTrying(false)
      clearTimeout(wait)
    }
  }, [sent, whole])
  const said = [...(work.error?.problems ?? []), ...(trial?.problems ?? [])].filter((p, i, all) => all.findIndex(q => q.place === p.place && q.message === p.message) === i)
  useEffect(() => { // the assistant can say what is wrong here
    problemsNow = said
    return () => { problemsNow = [] }
  })
  const wrong = (place: string, n: string) => said.find(p => p.place === place && p.fields?.[n])?.fields![n] ?? (missing && holes[place]?.includes(n) ? 'required' : undefined)
  const at = (place: string) => said.filter(p => p.place === place && p.code !== 'validation')
  const save = (step: string) => {
    if (!whole) {
      setMissing(true)
      setTimeout(() => box.current?.querySelector<HTMLElement>('[aria-invalid] , [aria-invalid] input')?.focus(), 50)
      return
    }
    void work.run(async () => {
      const send = (more: object) => api<Detail>('POST', `compose/${entity}`, { ...sent, step, ...more }, key + step)
      let made: Detail
      try {
        made = await send({})
      } catch (x) {
        if (!(x instanceof Refusal) || x.code !== 'confirm' || !confirm(text.refusal(x))) throw x
        made = await send({ confirm: true })
      }
      holdPage(null)
      tell(`${text.say(step ? 'submitted' : 'saved_draft', { n: made.number || `#${made.id}` })}`)
      go(`/e/${entity}/${made.id}`)
    })
  }
  const facts = (p: Composing['parts'][number], n: string) => p.facts?.[n] && node.values[n] ? <Facts key={`facts-${n}`} entity={e.fields[n]!.to} id={Number(node.values[n])} fields={p.facts[n]!} /> : null
  const steps = e.workflow?.transitions[page.step]
  return (
    <form ref={box} noValidate className="compose" onSubmit={x => x.preventDefault()}>
      <div className="stack">
        {page.parts.map((p, i) => {
          const note = text.language === 'ar' ? p.note_ar : p.note
          const kind = p.lines && kinds.find(k => k.entity === p.lines!.entity)
          if (p.lines && !kind) return null
          return (
            <section key={p.key} className="card" id={`part-${p.key}`}>
              <header><h2><span className="part-no" aria-hidden="true">{i + 1}</span>{text.language === 'ar' ? p.title_ar : p.title}</h2></header>
              {note && <p className="quiet note" dir="auto">{note}</p>}
              {p.fields && <><div className="fields c3">{p.fields.filter(n => shownHere(e, n, top[n as keyof typeof top])).map(n => (
                <Input key={n} entity={entity} name={n} value={(e.fields[n]!.writable ? node.values[n] : top[n as keyof typeof top]) ?? null} label={node.labels[n]} values={top} error={wrong('', n)} onChange={(v, label) => choose(n, v, label)} />
              ))}</div>{p.fields.map(n => facts(p, n))}</>}
              {kind && <Lines kind={kind} above={{ name: kind.link, values: top }} lines={node.lines[kind.entity] ?? []} place={kind.entity} wrong={wrong} at={at} onChange={lines => change({ ...node, lines: { ...node.lines, [kind.entity]: lines } })} />}
            </section>
          )
        })}
      </div>
      <aside className="review">
        <section className="card stack">
          <header><h2>{text.say('review')}</h2>{trying && <span className="chip">{text.say('checking')}</span>}{!trying && trial && !trial.problems.length && <span className="chip good"><Icon name="check" />{text.say('no_problems')}</span>}</header>
          <div role="status" className="stack">
            {!whole && <div className="banner"><Icon name="info" /><div>{text.say('still_missing', { n: Object.values(holes).reduce((a, b) => a + b.length, 0) })}</div></div>}
            {said.length > 0 && <div className="banner bad"><Icon name="warn" /><div><p><b>{text.say('problems', { n: said.length })}</b></p><ul className="plain">{said.map((p, i) => <li key={i}><Said problem={p} place={placed(meta, text, p.place)} entity={p.place ? p.place.split('.').at(-2)! : entity} /></li>)}</ul></div></div>}
          </div>
          <div className="all" tabIndex={0} role="group" aria-label={text.say('review')}><Summary entity={e} kinds={kinds} node={node} totals={{ ...counted, ...(trial?.record?.values ?? {}) }} /></div>
          {work.error && !work.error.problems.length && <Failure error={work.error} />}
          <footer className="row end">
            <button type="button" className="btn" disabled={work.busy} onClick={() => save('')}><Icon name="save" />{text.say('save_draft')}</button>
            {steps && page.step && <button type="button" className="btn primary" disabled={work.busy} aria-busy={work.busy} onClick={() => save(page.step)}><Icon name="send" turn />{text.label(steps)}</button>}
          </footer>
        </section>
      </aside>
    </form>
  )
}

/** A field that only others may write is shown when it says something; what the application works out always stands there. */
const shownHere = (e: Entity, n: string, v: unknown) => (f => !!f && (f.writable || !!f.compute || !!f.rollup || (v !== null && v !== undefined && v !== '')))(e.fields[n])

/** A value and everything that depends on it. */
function changed(e: Entity, l: Node, n: string, v: Value, label = ''): Node {
  return { ...l, values: { ...l.values, [n]: v === '' ? null : v, ...Object.fromEntries(dependents(e, n).filter(d => d in l.values).map(d => [d, null])) }, labels: { ...l.labels, [n]: label } }
}

/** Where a problem is, in words: Leg 2, Stop 1. */
function placed(meta: Meta, text: Text, place: string): string {
  const parts = place.split('.')
  const words: string[] = []
  for (let i = 0; i + 1 < parts.length; i += 2) if (meta.entities[parts[i]!]) words.push(`${text.label(meta.entities[parts[i]!]!)} ${Number(parts[i + 1]) + 1}`)
  return words.join(text.language === 'ar' ? '، ' : ', ')
}

/** One problem with the records it collides with. What an authorised person may set aside says so. */
export function Said({ problem: p, place = '', entity }: { problem: Problem; place?: string; entity?: string }) {
  const { meta, text } = useApp()
  const fields = Object.entries(p.fields ?? {})
  const e = entity ? meta.entities[entity] : undefined
  const words = p.code === 'validation' && fields.length ? fields.map(([n, c]) => `${e?.fields[n] ? text.label(e.fields[n]!) : text.maybe(n)}: ${text.wrong(c, e?.fields[n])}`).join(', ') : (text.language === 'ar' && p.message_ar) || p.message
  return <span>{place && <b>{place}: </b>}<span dir="auto">{words}</span>{p.records.map((r: Linked) => <span key={`${r.entity}${r.id}`}> <Link to={`/e/${r.entity}/${r.id}`} className="nowrap" blank><Icon name="link" /><span dir="auto">{r.title}</span></Link></span>)}{p.override && <small> {text.say('may_override')}</small>}</span>
}

function Lines({ kind, above, lines, place, wrong, at, onChange }: {
  kind: LineKind; above: { name: string; values: Values }; lines: Node[]; place: string; wrong: (place: string, field: string) => string | undefined; at: (place: string) => Problem[]; onChange: (lines: Node[]) => void
}) {
  const { meta, text } = useApp()
  const e = meta.entities[kind.entity]!
  const small = kind.lines.length === 0
  const set = (i: number, l: Node) => onChange(lines.map((x, n) => (n === i ? l : x)))
  const move = (i: number, by: number) => {
    const next = [...lines]
    next.splice(i + by, 0, ...next.splice(i, 1))
    onChange(next)
  }
  const name = text.label(e)
  return (
    <div className={`lines-of${small ? ' small' : ''}`}>
      <ol>{lines.map((l, i) => {
        const here = `${place}.${i}`
        const follows = i > 0 && !l.free && Object.keys(kind.follow).length > 0
        const values = { ...l.values, id: l.id ?? null, [above.name]: above.values } as Values
        return (
          <li key={l.key} className="line">
            <header className="row apart"><h3>{name} {kind.order ? i + 1 : ''}{!small && <Ends kind={kind} line={l} />}</h3>
              <div className="row tools">
                {kind.order && <><button type="button" className="btn plain icon small" disabled={i === 0} aria-label={`${text.say('move_up')}: ${name} ${i + 1}`} onClick={() => move(i, -1)}><Icon name="down" /></button>
                  <button type="button" className="btn plain icon small" disabled={i === lines.length - 1} aria-label={`${text.say('move_down')}: ${name} ${i + 1}`} onClick={() => move(i, 1)}><Icon name="down" /></button></>}
                <button type="button" className="btn plain icon small" disabled={lines.length <= kind.minimum} aria-label={`${text.say('remove')}: ${name} ${i + 1}`} onClick={() => onChange(lines.filter((_, n) => n !== i))}><Icon name="trash" /></button>
              </div></header>
            {at(here).map((p, n) => <p key={n} className="wrong" role="alert"><Icon name="warn" /> <Said problem={p} entity={kind.entity} /></p>)}
            {follows && <p className="follow"><Icon name="link" /><span><bdi>{Object.keys(kind.follow).map(n => l.labels[n]).filter(Boolean).join(' · ') || '–'}</bdi> <small>{text.say('follows', { n: `${name} ${i}` })}</small></span>
              <button type="button" className="btn plain small" onClick={() => confirm(text.say('unfollow_sure')) && set(i, { ...l, free: true })}>{text.say('unfollow')}</button></p>}
            <div className="fields">{kind.fields.filter(n => shownHere(e, n, l.values[n]) && !(follows && n in kind.follow)).map(n => (
              e.fields[n]!.writable ? <Input key={n} entity={kind.entity} name={n} value={l.values[n] ?? null} label={l.labels[n]} values={values} error={wrong(here, n)} onChange={(v, label) => set(i, changed(e, l, n, v, label))} />
                : <Labelled key={n} label={text.label(e.fields[n]!)}>{tie => <input {...tie} readOnly value={text.show(e.fields[n]!, worked(e, l.values, text)[n] ?? l.values[n] ?? null, l.labels[n])} />}</Labelled>
            ))}</div>
            {meta.map?.legs === kind.entity && <Distance line={l} onTake={(n, v) => set(i, changed(e, l, n, v))} />}
            {Object.entries(kind.facts ?? {}).map(([n, shown]) => (l.values[n] ? <Facts key={n} entity={e.fields[n]!.to} id={Number(l.values[n])} fields={shown} /> : null))}
            {kind.lines.map(k => meta.entities[k.entity] && <div key={k.entity} className="below"><Lines kind={k} above={{ name: k.link, values: { ...l.values, ...totals(e, l) } }} lines={l.lines[k.entity] ?? []} place={`${here}.${k.entity}`} wrong={wrong} at={at}
              onChange={next => set(i, { ...l, lines: { ...l.lines, [k.entity]: next } })} /></div>)}
          </li>
        )
      })}</ol>
      {at(place).map((p, n) => <p key={n} className="wrong" role="alert"><Icon name="warn" /> <Said problem={p} /></p>)}
      <button type="button" className={`btn${small ? ' small' : ''}`} onClick={() => onChange([...lines, fresh(meta, kind)])}><Icon name="plus" />{text.say('add_line', { n: name })}</button>
    </div>
  )
}

/** From where to where, when the map knows it. */
function Ends({ kind, line }: { kind: LineKind; line: Node }) {
  const { meta, text } = useApp()
  if (meta.map?.legs !== kind.entity) return null
  const [a, b] = [line.labels[meta.map.from], line.labels[meta.map.to]]
  return a || b ? <span className="ends">: <bdi>{a || '…'}</bdi> {text.language === 'ar' ? '←' : '→'} <bdi>{b || '…'}</bdi></span> : null
}

interface Route { source: 'none' | 'routing' | 'unavailable'; straight?: number; distance?: number; minutes?: number }

/** The way between the two stations. Only a routing service gives a distance by road; the straight line is always named as one. */
function Distance({ line, onTake }: { line: Node; onTake: (field: string, value: Value) => void }) {
  const { meta, text } = useApp()
  const m = meta.map!
  const [from, to] = [line.values[m.from], line.values[m.to]]
  const [way, setWay] = useState<Route | null>(null)
  useEffect(() => {
    setWay(null)
    if (!from || !to || from === to) return
    let wanted = true
    api<Route>('GET', `map/route${query({ from: String(from), to: String(to) })}`).then(got => wanted && setWay(got), () => {})
    return () => { wanted = false }
  }, [from, to])
  if (!way?.straight) return null
  return (
    <p className="quiet way"><Icon name="map" /> {way.source === 'routing' ? text.say('way_road', { n: text.amount(way.distance!), m: text.span(way.minutes!) }) : text.say(way.source === 'none' ? 'way_straight' : 'way_failed', { n: text.amount(way.straight) })}
      {way.source === 'routing' && m.distance && String(line.values[m.distance] ?? '') !== String(way.distance) && <button type="button" className="btn plain small" onClick={() => onTake(m.distance!, String(way.distance))}>{text.say('take_over')}</button>}</p>
  )
}

/** What people need to know about the chosen vehicle or driver. */
export function Facts({ entity, id, fields }: { entity: string; id: number; fields: string[] }) {
  const { meta, text } = useApp()
  const e = meta.entities[entity]
  const r = useLoaded(() => api<Detail>('GET', `records/${entity}/${id}`), `${entity}/${id}`)
  if (!e || r.error || !r.data) return null
  return <dl className="facts compact">{fields.filter(n => e.fields[n]).map(n => <div key={n}><dt>{text.label(e.fields[n]!)}</dt><dd><span dir="auto">{text.show(e.fields[n]!, r.data!.values[n] ?? null, r.data!.labels[n]) || '–'}</span></dd></div>)}</dl>
}

/** The whole record in a few lines, as it will be saved. */
function Summary({ entity: e, kinds, node, totals: sums }: { entity: Entity; kinds: LineKind[]; node: Node; totals: Values }) {
  const { meta, text } = useApp()
  const rows: [string, ReactNode][] = [...Object.entries(node.values).filter(([n, v]) => e.fields[n]?.writable && !empty(v)).map(([n, v]): [string, ReactNode] => [text.label(e.fields[n]!), text.show(e.fields[n]!, v, node.labels[n])]),
    ...Object.entries(sums).filter(([n, v]) => e.fields[n] && !e.fields[n]!.writable && !empty(v) && (e.fields[n]!.rollup || e.fields[n]!.compute)).map(([n, v]): [string, ReactNode] => [text.label(e.fields[n]!), text.show(e.fields[n]!, v)])]
  return (
    <>
      <dl className="facts compact">{rows.map(([n, v]) => <div key={n}><dt>{n}</dt><dd dir="auto">{v}</dd></div>)}</dl>
      {kinds.map(k => {
        const of = meta.entities[k.entity]!
        const all = node.lines[k.entity] ?? []
        return all.length > 0 && <div key={k.entity}><h3>{text.plural(of)} ({all.length})</h3><ol className="tight">{all.map(l => (
          <li key={l.key} dir="auto">{k.fields.filter(n => of.fields[n] && !empty(l.values[n]) && (of.fields[n]!.type !== 'text' || of.fields[n]!.values.length)).map(n => text.show(of.fields[n]!, l.values[n]!, l.labels[n])).join(' · ') || '–'}
            {k.lines.map(x => (l.lines[x.entity]?.length ? <small key={x.entity}> {text.plural(meta.entities[x.entity]!)}: {l.lines[x.entity]!.length}</small> : null))}</li>
        ))}</ol></div>
      })}
    </>
  )
}
