import { useEffect, useRef, useState, type ReactNode } from 'react'
import { api, intention, query, Refusal } from './api'
import { Comparison } from './desk'
import { Grid, recordTitle, START } from './grid'
import { dependents, Input } from './inputs'
import { hiddenFields, layoutOf, sectionLook } from './layout'
import { tone } from './look'
import { Plan } from './map'
import { Dialog, Empty, Failure, Head, Icon, Labelled, Link, Loaded, Menu, State, Tabs, useLoaded, useWork } from './parts'
import { go, holdPage } from './route'
import { localTime, useApp, utcTime, type Text } from './text'
import type { Ask, Detail, Entity, Value, Values } from './types'

/** The sections with the fields that are there for these values, and how the designer arranged them. */
const shown = (name: string, e: Entity, values: Values, writing: boolean) => {
  const hidden = hiddenFields(name, e, values)
  return e.screen.sections.map((s, i) => ({ ...s, at: String(i), look: sectionLook(name, s.fields), fields: s.fields.filter(n => !hidden.has(n) && (!writing || e.fields[n]?.writable)) })).filter(s => s.fields.length)
}

export function NewPage({ entity, at }: { entity: string; at: URL }) {
  const { meta, text, tell } = useApp()
  const e = meta.entities[entity]!
  const known = (n: string, type: string) => e.fields[n]?.type === type
  const given = Object.fromEntries([...at.searchParams].filter(([n, v]) => known(n, 'reference') && /^\d+$/.test(v)).map(([n, v]) => [n, Number(v)]))
  // The assistant fills in the form with everything it has understood; then there is no record above to go back to.
  const filled = at.searchParams.has('filled')
  const more: Values = !filled ? {} : Object.fromEntries([...at.searchParams].filter(([n, v]) => (known(n, 'integer') && /^\d+$/.test(v)) || (known(n, 'datetime') && /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$/.test(v)))
    .map(([n, v]) => [n, known(n, 'integer') ? Number(v) : v]))
  const watch = filled && at.searchParams.has('watch') && meta.assistant?.use ? { ...given, ...more } : undefined
  const above = filled ? undefined : Object.entries(given)[0]
  const start: Values = Object.fromEntries(Object.entries(e.fields).filter(([, f]) => f.writable).map(([n, f]) => [n, (watch ? undefined : given[n] ?? more[n]) ?? f.default ?? (f.required && ['switch', 'checkbox'].includes(layoutOf(entity).fields[n]?.widget ?? '') ? false : null)]))
  const names = useLoaded(async () => Object.fromEntries(await Promise.all(Object.entries(given).map(async ([n, id]) => {
    const to = e.fields[n]!.to
    return [n, recordTitle(meta.entities[to]!, await api<Detail>('GET', `records/${to}/${id}`), text)]
  }))) as Record<string, string>, at.search)
  return (
    <>
      <Head title={`${text.say('add')}: ${text.label(e)}`} crumbs={[['/', text.say('home')], [`/e/${entity}`, text.plural(e)]]} />
      <Loaded of={names}>{labels => (
        <Form entity={entity} fresh start={start} labels={labels} watch={watch} onCancel={() => go(above ? `/e/${e.fields[above[0]]!.to}/${above[1]}` : `/e/${entity}`)}
          save={async (values, key) => {
            const made = await sure(text, more => api<Detail>('POST', `records/${entity}`, { values, ...more }, key))
            holdPage(null)
            tell([text.say('saved'), ...(made.warnings ?? []).map(w => w.message)].join(' '))
            go(above ? `/e/${e.fields[above[0]]!.to}/${above[1]}` : `/e/${entity}/${made.id}`)
          }} />
      )}</Loaded>
    </>
  )
}

/** Saves. When something lies in the same time, it asks first, and saves only if the person still wants it. */
export async function sure(text: Text, save: (more: { confirm?: true }) => Promise<Detail>): Promise<Detail> {
  try {
    return await save({})
  } catch (e) {
    if (!(e instanceof Refusal) || e.code !== 'confirm' || !confirm(text.refusal(e))) throw e
    return save({ confirm: true })
  }
}

/** The form of a record. Of an existing record it sends only what was changed. */
export function Form({ entity, id, fresh, start, labels, watch, fixed = [], save, onCancel }: {
  entity: string; id?: number; fresh?: boolean; start: Values; labels: Record<string, string>; watch?: Values; fixed?: string[]; save: (values: Values, key: string) => Promise<void>; onCancel: () => void
}) {
  const { meta, text } = useApp()
  const e = meta.entities[entity]!
  const [values, setValues] = useState(start)
  const [names, setNames] = useState(watch ? {} : labels)
  const [emptied, setEmptied] = useState<string[]>([])
  const [key, setKey] = useState(intention)
  const work = useWork()
  const dirty = Object.keys(values).some(n => values[n] !== start[n])
  useEffect(() => {
    holdPage(dirty ? () => confirm(text.say('leave_sure')) : null)
    const ask = (x: BeforeUnloadEvent) => dirty && x.preventDefault()
    window.addEventListener('beforeunload', ask)
    return () => {
      window.removeEventListener('beforeunload', ask)
      holdPage(null)
    }
  }, [dirty, text])
  const change = (name: string, value: Value, label = '') => {
    guide.stop() // whoever types takes over
    const gone = dependents(e, name).filter(n => values[n] !== null && values[n] !== undefined)
    setValues({ ...values, [name]: value === '' ? null : value, ...Object.fromEntries(gone.map(n => [n, null])) })
    setNames({ ...names, [name]: label })
    setEmptied(gone)
    setKey(intention()) // another content is another intention
  }
  const [missing, setMissing] = useState<Record<string, string>>({})
  const wrong: Record<string, string> = { ...work.error?.fields, ...missing }
  const all = shown(entity, e, values, true).map(s => ({ ...s, fields: s.fields.filter(n => !fixed.includes(n)) })).filter(s => s.fields.length)
  // Going step by step helps with a new record. Whoever corrects one goes straight to the place.
  const plan = layoutOf(entity).layout
  const mode = e.screen.sections.length < 2 || !all.length ? 'page' : plan === 'steps' && !fresh ? 'tabs' : plan
  const [open, setOpen] = useState('')
  const at = Math.max(0, all.findIndex(s => s.at === open))
  const guide = useGuide(entity, watch, n => setOpen(shown(entity, e, { ...values, ...watch }, true).find(s => s.fields.includes(n))?.at ?? ''), n => {
    setValues(now => ({ ...now, [n]: watch![n]! }))
    setNames(now => ({ ...now, [n]: labels[n] ?? '' }))
    setKey(intention())
  })
  const title = (s: (typeof all)[number]) => (text.language === 'ar' ? s.title_ar : s.title) || text.say('details')
  const faulty = (s: (typeof all)[number]) => s.fields.some(n => wrong[n])
  useEffect(() => { // the first part with a mistake opens, so nobody has to look for it
    const first = work.error && all.find(faulty)
    if (first) setOpen(first.at)
  }, [work.error])
  const forward = () => {
    const none = Object.fromEntries(all[at]!.fields.filter(n => e.fields[n]!.required && (values[n] === null || values[n] === undefined || values[n] === '')).map(n => [n, 'required']))
    setMissing(none)
    if (!Object.keys(none).length) setOpen(all[at + 1]!.at)
  }
  const last = mode !== 'steps' || at === all.length - 1
  return (
    <form noValidate className="stack" onSubmit={s => {
      s.preventDefault()
      if (guide.now) return
      if (!last) return forward()
      setMissing({})
      const hidden = hiddenFields(entity, e, values)
      const sent = Object.entries(values).map(([n, v]): [string, Value] => [n, hidden.has(n) ? null : v]) // what is not shown is not kept
      void work.run(() => save(Object.fromEntries(sent.filter(([n, v]) => e.fields[n]?.writable && (fresh ? v !== null : v !== start[n]))), key))
    }}>
      <Wrong error={work.error} entity={e} />
      {watch && <div className="banner"><Icon name="info" /><div className="row"><p role="status" className="grow">{guide.now ? text.say('guide_now', { n: text.label(e.fields[guide.now]!), m: guide.at + 1, k: guide.of })
        : text.say(guide.at < guide.of ? 'guide_stopped' : 'guide_done', { n: guide.at, m: guide.of })}</p>{guide.now && <button type="button" className="btn" onClick={guide.stop}>{text.say('stop')}</button>}</div></div>}
      {mode === 'tabs' && <Tabs name="part" now={all[at]!.at} onPick={setOpen} tabs={all.map(s => ({ key: s.at, label: title(s), wrong: faulty(s) }))} />}
      {mode === 'steps' && <><ol className="steps" tabIndex={0} aria-label={text.say('step', { n: at + 1, m: all.length })}>{all.map((s, i) => <li key={s.at} className={i < at ? 'done' : ''} aria-current={i === at ? 'step' : undefined}>{title(s)}</li>)}</ol>
        <p role="status" className="sr">{text.say('step', { n: at + 1, m: all.length })}: {title(all[at]!)}</p></>}
      {all.map((s, i) => {
        const note = text.language === 'ar' ? s.look?.note_ar : s.look?.note
        const fields = <>{note && <p className="quiet note" dir="auto">{note}</p>}<div className={`fields c${s.columns}`}>{s.fields.map(n => (
          <Input key={n} entity={entity} name={n} value={values[n] ?? null} label={names[n]} values={id ? { ...values, id } : values} error={wrong[n]} now={guide.now === n} onChange={(v, label) => change(n, v, label)} />
        ))}</div></>
        const panel = mode === 'tabs' ? { role: 'tabpanel', id: i === at ? 'part-panel' : undefined, 'aria-labelledby': `part-${s.at}` } : {}
        return (
          <div key={s.at} hidden={mode !== 'page' && i !== at} {...panel}><fieldset className="card"><legend className="sr">{title(s)}</legend>
            {mode === 'page' && s.look?.fold
              ? <Fold title={title(s)} open={faulty(s) || s.fields.some(n => e.fields[n]!.required)}>{fields}</Fold>
              : <>{s.title && mode !== 'tabs' && <h2 aria-hidden="true">{title(s)}</h2>}{fields}</>}
          </fieldset></div>
        )
      })}
      <p role="status" className="quiet">{emptied.length > 0 && text.say('emptied', { n: emptied.map(n => text.label(e.fields[n]!)).join(', ') })}</p>
      <div className="card row end stay"><button type="button" className="btn" onClick={onCancel}>{text.say('cancel')}</button>
        {mode === 'steps' && at > 0 && <button type="button" className="btn" onClick={() => setOpen(all[at - 1]!.at)}>{text.say('previous')}</button>}
        {last ? <button key="save" className="btn primary" aria-busy={work.busy} disabled={work.busy || !!guide.now}><Icon name="save" />{text.say('save')}</button> : <button key="next" className="btn primary">{text.say('next')}</button>}</div>
    </form>
  )
}

/** The assistant fills in the form of the person, one field after the other, until it is done or somebody stops it. It never saves. */
function useGuide(entity: string, watch: Values | undefined, show: (field: string) => void, fill: (field: string) => void) {
  const { meta } = useApp()
  const order = watch ? meta.entities[entity]!.screen.sections.flatMap(s => s.fields).filter(n => n in watch) : []
  const [at, setAt] = useState(0)
  const [running, setRunning] = useState(!!order.length)
  const now = running ? order[at] : undefined
  const told = (done: number, stopped: boolean) => void api('POST', 'assistant/fills', { entity, fields: order.slice(0, done), stopped }).catch(() => undefined) // only a note
  useEffect(() => {
    if (!now) return
    show(now)
    const wait = setTimeout(() => {
      fill(now)
      setAt(at + 1)
      if (at + 1 === order.length) {
        setRunning(false)
        told(at + 1, false)
      }
    }, PACE)
    const seen = requestAnimationFrame(() => document.querySelector('.field.now')?.scrollIntoView?.({ block: 'center' }))
    return () => {
      clearTimeout(wait)
      cancelAnimationFrame(seen)
    }
  }, [now])
  return {
    now, at, of: order.length, stop: () => {
      if (!running) return
      setRunning(false)
      told(at, true)
    },
  }
}
const PACE = 900 // milliseconds for a field: slow enough to follow

/** A part that starts closed. A mistake in it opens it. */
function Fold({ title, open, children }: { title: string; open: boolean; children: ReactNode }) {
  const [seen, setSeen] = useState(open)
  useEffect(() => { if (open) setSeen(true) }, [open])
  return <details className="fold flat" open={seen} onToggle={x => setSeen(x.currentTarget.open)}><summary>{title}<Icon name="down" /></summary><div>{children}</div></details>
}

function Wrong({ error, entity: e }: { error: Refusal | null; entity: Entity }) {
  const { text } = useApp()
  const fields = Object.entries(error?.fields ?? {})
  if (!error || !fields.length) return <Failure error={error} />
  return (
    <div role="alert" className="banner bad"><Icon name="error" /><div><p>{text.say('errors')}</p>
      <ul>{fields.map(([n, code]) => <li key={n}>{e.fields[n] ? text.label(e.fields[n]) : n}: {text.wrong(code, e.fields[n])}</li>)}</ul></div>
    </div>
  )
}

export function RecordPage({ entity, id }: { entity: string; id: number }) {
  const { meta, text, tell } = useApp()
  const e = meta.entities[entity]!
  const record = useLoaded(() => api<Detail>('GET', `records/${entity}/${id}`), `${entity}/${id}`)
  const [editing, setEditing] = useState(false)
  const [action, setAction] = useState('')
  const [tab, setTab] = useState('')
  const [hints, setHints] = useState<string[]>([])
  const work = useWork()
  const done = (next: Detail) => {
    setEditing(false)
    setAction('')
    setHints((next.warnings ?? []).map(w => w.message))
    if (next.hidden) {
      tell(text.say('hidden_now'))
      go('/')
    } else if (next.id === id) {
      record.set(next)
      tell(text.say('saved'))
    } else {
      go(`/e/${entity}/${next.id}`)
    }
  }
  const flow = e.workflow
  const compare = meta.compare?.find(c => c.entity === entity)
  const nameOf = (a: string) => (flow?.transitions[a] ? text.label(flow.transitions[a]) : text.maybe(a))
  const act = (r: Detail, a: string, comment = '', to = '', more: StepValues = {}) => work.run(async () =>
    done(await api('POST', a === 'reverse' ? `records/${entity}/${id}/reverse` : `records/${entity}/${id}/actions/${a}`, { version: r.version, comment, to, ...more }, more.values || more.code ? intention() : `${entity}-${id}-${r.version}-${a}`)))
  return (
    <Loaded of={record}>{r => {
      const children = e.children.filter(c => meta.entities[c.entity])
      const tabs: [string, string, () => ReactNode][] = [
        ...children.map((c): [string, string, () => ReactNode] => [`${c.entity}.${c.field}`, text.plural(meta.entities[c.entity]!), () => <Lines key={c.entity} entity={c.entity} field={c.field} id={id} open={r.can.update} />]),
        ...(compare ? [['comparison', text.say('comparison'), () => <Comparison of={compare} id={id} />] as [string, string, () => ReactNode]] : []),
        ...(meta.map?.entity === entity ? [['map', text.label(meta.map), () => <Plan trip={id} />] as [string, string, () => ReactNode]] : []),
        ...(e.calendar ? [['calendar', text.say('calendar'), () => <Calendar entity={entity} id={id} />] as [string, string, () => ReactNode]] : []),
        ...(e.attachments ? [['files', text.say('files'), () => <Files entity={entity} id={id} may={e.can.update} />] as [string, string, () => ReactNode]] : []),
        ['changes', text.say('changes'), () => <Changes entity={entity} record={r} />],
      ]
      const now = tabs.find(([k]) => k === tab) ?? tabs[0]!
      return (
        <>
          <Head title={recordTitle(e, r, text)} beside={<State entity={entity} state={r.state} />} note={text.say('last_change', { n: r.updated_by, m: text.time(r.updated_at) })}
            crumbs={[['/', text.say('home')], [`/e/${entity}`, text.plural(e)]]}>
            {!editing && <>
              {meta.dashboards?.filter(d => d.about === entity).map(d => <Link key={d.key} className="btn" to={`/d/${d.key}${query({ scope: JSON.stringify({ [entity]: String(id) }) })}`}><Icon name="dashboard" />{text.label(d)}</Link>)}
              {r.can.update && meta.compose?.[entity] && <Link className="btn" to={`/e/${entity}/${id}/edit`}><Icon name="edit" />{text.say('edit')}</Link>}
              {r.can.update && !meta.compose?.[entity] && <button className="btn" onClick={() => {
                setHints([])
                setEditing(true)
              }}><Icon name="edit" />{text.say('edit')}</button>}
              {r.can.actions.map((a, i) => (
                <button key={a} className={`btn${tone(a) === 'bad' ? ' danger' : i || a === 'withdraw' ? '' : ' primary'}`} disabled={work.busy} onClick={() => {
                  work.forget()
                  if (flow?.transitions[a]?.comment || flow?.transitions[a]?.code || flow?.transitions[a]?.fields?.length || ['approve', 'reject', 'delegate'].includes(a)) setAction(a)
                  else void act(r, a)
                }}>{nameOf(a)}</button>
              ))}
              <Menu look="btn icon" wide={false} name={text.say('more')} label={<Icon name="more" />}>
                <button className="item" onClick={() => window.print()}><Icon name="print" />{text.say('print')}</button>
                {r.can.copy && <button className="item" onClick={() => setAction('copy')}><Icon name="copy" />{text.say('copy')}</button>}
                {r.can.reverse && <button className="item" onClick={() => setAction('reverse')}><Icon name="refresh" />{text.say('reverse')}</button>}
                {r.can.delete && <button className="item danger" onClick={() => setAction('delete')}><Icon name="trash" />{text.say('remove')}</button>}
              </Menu>
            </>}
          </Head>
          {flow && r.state && !editing && <Progress entity={entity} record={r} />}
          {!action && <Failure error={work.error} />}
          {hints.length > 0 && <div role="status" className="banner warn"><Icon name="warn" /><div><p>{text.say('hints')}</p><ul>{hints.map(h => <li key={h} dir="auto">{h}</li>)}</ul></div></div>}
          {!!r.notices?.length && <div role="status" className="banner warn"><Icon name="warn" /><ul>{r.notices.map((n, i) => <li key={i} dir="auto"><b>{text.label(n)}</b>{n.title && ` · ${n.title}`} · {text.time(n.from)} – {text.time(n.to)}</li>)}</ul></div>}
          {r.reverses !== null && <div className="banner"><Icon name="info" /><div><Link to={`/e/${entity}/${r.reverses}`}>{text.say('reverses', { n: r.reverses })}</Link></div></div>}
          {r.pending && <div className="banner warn"><Icon name="clock" /><div>
            <p><b>{text.say('waits', { n: nameOf(r.pending.action) })}</b> · {text.say('by', { n: r.pending.by })} · {text.time(r.pending.at)}{r.pending.escalated && ` · ${text.say('waits_escalated')}`}</p>
            <ul>{r.pending.steps.map((s, i) => <li key={i}>{meta.roles[s.role] ? text.label(meta.roles[s.role]!) : text.maybe(s.role)}: {s.given.length}/{s.need}{s.given.length > 0 && ` (${s.given.join(', ')})`}</li>)}</ul>
          </div></div>}
          <div className={flow && !editing ? 'cols wide-start' : 'stack'}><div className="stack">
          {editing
            ? <Form entity={entity} id={id} start={r.values} labels={r.labels} onCancel={() => setEditing(false)}
                save={async values => done(await sure(text, more => api<Detail>('PUT', `records/${entity}/${id}`, { version: r.version, values, ...more })))} />
            : shown(entity, e, r.values, false).map(s => (
              <section key={s.at} className="card">{s.title && <header><h2>{text.language === 'ar' ? s.title_ar : s.title}</h2></header>}
                <dl className={`facts c${s.columns}`}>{s.fields.map(n => {
                  const f = e.fields[n]!
                  const words = text.show(f, r.values[n] ?? null, r.labels[n]) + (f.after && r.values[f.after] && r.values[n] ? text.daysOn(String(r.values[f.after]), String(r.values[n])) : '')
                  return <div key={n} className={f.format === 'multiline' ? 'wide' : ''}><dt>{text.label(f)}</dt>
                    <dd>{!words ? '–' : f.type === 'reference' && meta.entities[f.to] ? <Link to={`/e/${f.to}/${r.values[n]}`}>{words}</Link> : <span dir="auto">{words}</span>}</dd></div>
                })}</dl>
              </section>
            ))}
          {!editing && <section className="card">
            <Tabs name="tab" now={now[0]} onPick={setTab} tabs={tabs.map(([key, label]) => ({ key, label }))} />
            <div role="tabpanel" id="tab-panel" aria-labelledby={`tab-${now[0]}`} key={`${now[0]}-${r.version}`}>{now[2]()}</div>
          </section>}
          </div>{flow && !editing && <section className="card"><header><h2>{text.say('history')}</h2></header><History entity={entity} record={r} /></section>}</div>
          {action === 'delete' && <Dialog title={text.say('remove')} onClose={() => setAction('')}>
            <p>{text.say('remove_sure')}</p><Failure error={work.error} />
            <footer className="row end"><button className="btn" onClick={() => setAction('')}>{text.say('cancel')}</button><button className="btn danger" disabled={work.busy} onClick={() => work.run(async () => {
              await api('DELETE', `records/${entity}/${id}?version=${r.version}`)
              tell(text.say('saved'))
              go(`/e/${entity}`)
            })}>{text.say('remove')}</button></footer>
          </Dialog>}
          {action === 'copy' && <Copying entity={entity} record={r} onClose={() => setAction('')} />}
          {action && action !== 'delete' && action !== 'copy' && <Decide title={nameOf(action)} needsComment={action === 'reverse' || Boolean(flow?.transitions[action]?.comment)} person={action === 'delegate'}
            entity={entity} record={r} step={flow?.transitions[action]} error={work.error} busy={work.busy} onClose={() => setAction('')} onDone={(comment, to, more) => void act(r, action, comment, to, more)} />}
        </>
      )
    }}</Loaded>
  )
}

export interface StepValues { values?: Values; employee_no?: string; code?: string }

export function Decide({ title, needsComment, person, entity, record, step, error, busy, onClose, onDone }: {
  title: string; needsComment: boolean; person: boolean; entity: string; record: Detail; step?: { code?: boolean; fields?: string[]; required?: string[] }; error: Refusal | null; busy: boolean
  onClose: () => void; onDone: (comment: string, to: string, more: StepValues) => void
}) {
  const { meta, text } = useApp()
  const e = meta.entities[entity]!
  const fields = step?.fields ?? []
  const [values, setValues] = useState<Values>(record.values)
  const [names, setNames] = useState(record.labels)
  return (
    <Dialog title={title} onClose={onClose}>
      <form className="stack" onSubmit={e => {
        e.preventDefault()
        const data = new FormData(e.currentTarget)
        onDone(String(data.get('comment') ?? '').trim(), String(data.get('to') ?? '').trim().toLowerCase(), {
          ...(fields.length ? { values: Object.fromEntries(fields.map(n => [n, values[n] ?? null])) } : {}),
          ...(step?.code ? { employee_no: String(data.get('employee_no') ?? '').trim(), code: String(data.get('code') ?? '') } : {}),
        })
      }}>
        {person && <Labelled label={text.say('person')} required>{tie => <input {...tie} name="to" autoComplete="off" />}</Labelled>}
        {fields.map(n => <Input key={n} entity={entity} name={n} value={values[n] ?? null} label={names[n]} values={{ ...values, id: record.id }} required={step?.required?.includes(n)} error={error?.fields[n]} onChange={(v, label) => {
          setValues({ ...values, [n]: v === '' ? null : v, ...Object.fromEntries(dependents(e, n).filter(d => fields.includes(d)).map(d => [d, null])) })
          setNames({ ...names, [n]: label ?? '' })
        }} />)}
        {step?.code && <div className="fields c2">
          <Labelled label={text.say('employee_no')} required>{tie => <input {...tie} name="employee_no" autoComplete="off" maxLength={20} />}</Labelled>
          <Labelled label={text.say('auth_code')} required error={error?.fields.code && text.say('invalid')}>{tie => <input {...tie} name="code" type="password" inputMode="numeric" autoComplete="off" maxLength={12} />}</Labelled>
        </div>}
        <Labelled label={text.say('comment')} required={needsComment}>{tie => <textarea {...tie} name="comment" rows={3} maxLength={2000} dir="auto" />}</Labelled>
        <Failure error={error} />
        <footer className="row end"><button type="button" className="btn" onClick={onClose}>{text.say('cancel')}</button><button className="btn primary" disabled={busy}>{title}</button></footer>
      </form>
    </Dialog>
  )
}

/** A copy at another time. What could not come along stays on the page with its reason until the person has read it. */
function Copying({ entity, record, onClose }: { entity: string; record: Detail; onClose: () => void }) {
  const { meta, text, tell } = useApp()
  const from = meta.entities[entity]!.copies!.from
  const [start, setStart] = useState<Value>(record.values[from] ?? null)
  const [made, setMade] = useState<Detail | null>(null)
  const [key, setKey] = useState(intention)
  const work = useWork()
  if (made) {
    return (
      <Dialog title={text.say('copied')} onClose={() => go(`/e/${entity}/${made.id}`)}>
        <p>{text.say('left_out')}</p>
        <ul>{made.left_out!.map((x, i) => <li key={i}><b>{text.label(meta.entities[x.entity]!)} {x.title}</b>: {(text.language === 'ar' && x.message_ar) || x.message}</li>)}</ul>
        <footer className="row end"><button className="btn primary" onClick={() => go(`/e/${entity}/${made.id}`)}>{text.say('open_copy')}</button></footer>
      </Dialog>
    )
  }
  return (
    <Dialog title={text.say('copy')} onClose={onClose}>
      <form className="stack" onSubmit={e => {
        e.preventDefault()
        void work.run(async () => {
          const got = await api<Detail>('POST', `records/${entity}/${record.id}/copy`, { start }, key)
          if (got.left_out?.length) return setMade(got)
          tell(text.say('copied'))
          go(`/e/${entity}/${got.id}`)
        })
      }}>
        <Input entity={entity} name={from} value={start} values={record.values} required error={work.error?.fields[from]} onChange={v => {
          setStart(v)
          setKey(intention())
        }} />
        <p className="quiet">{text.say('copy_note')}</p>
        <Wrong error={work.error} entity={meta.entities[entity]!} />
        <footer className="row end"><button type="button" className="btn" onClick={onClose}>{text.say('cancel')}</button><button className="btn primary" disabled={work.busy || !start}>{text.say('copy')}</button></footer>
      </form>
    </Dialog>
  )
}

/** The way of the record through its states. States that end it badly appear only when the record is there. */
function Progress({ entity, record }: { entity: string; record: Detail }) {
  const { meta, text } = useApp()
  const flow = meta.entities[entity]!.workflow!
  const order = Object.keys(flow.states)
  // a state that is only reached by going back, such as one for corrections, is no step of the way
  const back = (s: string) => { const into = Object.values(flow.transitions).filter(t => t.to === s && t.from); return into.length > 0 && into.every(t => t.from!.every(f => order.indexOf(f) > order.indexOf(s))) }
  const states = Object.entries(flow.states).filter(([s]) => s === record.state || (tone(s) !== 'bad' && !back(s)))
  const list = useRef<HTMLOListElement>(null)
  useEffect(() => { const now = list.current?.querySelector<HTMLElement>('[aria-current]'); if (now && list.current) list.current.scrollLeft = now.offsetLeft - (list.current.clientWidth - now.offsetWidth) / 2 }, [record.state])
  const at = states.findIndex(([s]) => s === record.state)
  if (states.length < 2 || at < 0) return null
  return (
    <section className="card"><ol ref={list} className="flow" tabIndex={0} aria-label={text.say('flow')}>{states.map(([s, state], i) => (
      <li key={s} className={tone(record.state) === 'bad' ? '' : i < at ? 'done' : ''} aria-current={i === at ? 'step' : undefined}>{text.label(state)}</li>
    ))}</ol></section>
  )
}

function Lines({ entity, field, id, open }: { entity: string; field: string; id: number; open: boolean }) {
  const [ask, setAsk] = useState<Ask>(START)
  return <Grid entity={entity} ask={ask} onAsk={setAsk} fixed={{ field, id, open }} />
}

function History({ entity, record }: { entity: string; record: Detail }) {
  const { meta, text } = useApp()
  const flow = meta.entities[entity]!.workflow!
  const nameOf = (a: string) => {
    const [first = '', ...rest] = a.split(':')
    return [flow.transitions[first] ? text.label(flow.transitions[first]) : text.maybe(first), ...rest].join(': ')
  }
  const state = (s: string) => (flow.states[s] ? text.label(flow.states[s]) : s)
  return (
    <ol className="trail">{[...record.history].reverse().map((h, i) => (
      <li key={i} className={i === 0 ? 'now' : tone(h.to) === 'bad' ? 'refused' : 'done'}><b>{nameOf(h.action)}</b> · <span dir="auto">{h.actor}</span> · <span className="quiet">{text.time(h.at)}</span>
        {h.from !== h.to && <div>{h.from && `${state(h.from)} ${text.language === 'ar' ? '←' : '→'} `}{state(h.to)}</div>}
        {h.comment && <blockquote dir="auto">{h.comment}</blockquote>}</li>
    ))}</ol>
  )
}

interface Use { entity: string; id: number | null; title: string; label: string; label_ar: string; from: string; to: string }
interface Uses { uses: Use[]; taken: Use[]; missing: { message: string; message_ar: string }[] }

/** A week of a vehicle, a driver or whatever else is booked, and every reason against a period. A use over midnight stands on both days, each with its own part. */
function Calendar({ entity, id }: { entity: string; id: number }) {
  const { text } = useApp()
  const later = (day: string, n: number) => new Date(Date.parse(`${day}T00:00:00Z`) + n * 86400000).toISOString().slice(0, 10)
  const today = localTime(new Date().toISOString().slice(0, 19), text.timezone).slice(0, 10)
  const [first, setFirst] = useState(today)
  const [period, setPeriod] = useState({ from: '', to: '' })
  const midnight = (day: string) => utcTime(`${day}T00:00`, text.timezone)
  const address = (from: string, to: string) => `records/${entity}/${id}/calendar${query({ from, to })}`
  const week = useLoaded(() => api<Uses>('GET', address(midnight(first), midnight(later(first, 7)))), first)
  const [answer, setAnswer] = useState<Uses | null>(null)
  const work = useWork()
  const clock = (utc: string, day: string) => (utc >= midnight(later(day, 1)) ? '24:00' : localTime(utc, text.timezone).slice(11))
  const named = (u: Use) => [text.label(u), u.title].filter(Boolean).join(' ')
  const change = (part: Partial<typeof period>) => {
    setPeriod({ ...period, ...part })
    setAnswer(null)
  }
  return (
    <div className="stack">
      <form className="toolbar scope" onSubmit={e => {
        e.preventDefault()
        void work.run(async () => setAnswer(await api<Uses>('GET', address(utcTime(period.from, text.timezone), utcTime(period.to, text.timezone)))))
      }}>
        {(['from', 'to'] as const).map(n => <Labelled key={n} label={text.say(n === 'to' ? 'until' : 'from')} required>{tie => <input {...tie} type="datetime-local" required value={period[n]} onChange={e => change({ [n]: e.target.value })} />}</Labelled>)}
        <button className="btn" disabled={work.busy}><Icon name="search" />{text.say('check_period')}</button>
      </form>
      <Failure error={work.error} />
      <div role="status">{answer && (answer.taken.length + answer.missing.length === 0
        ? <p className="banner good"><Icon name="done" />{text.say('available')}</p>
        : <div className="banner warn"><Icon name="warn" /><div><p>{text.say('not_available')}</p><ul>
            {answer.taken.map((u, i) => <li key={`u${i}`} dir="auto">{named(u)}: {text.time(u.from)} – {text.time(u.to)}</li>)}
            {answer.missing.map(m => <li key={m.message} dir="auto">{text.language === 'ar' ? m.message_ar : m.message}</li>)}
          </ul></div></div>)}</div>
      <nav className="pager" aria-label={text.say('calendar')}><span role="status">{text.date(first)} – {text.date(later(first, 6))}</span><span className="row">
        <button className="btn small" onClick={() => setFirst(later(first, -7))}><Icon name="back" turn />{text.say('previous')}</button>
        <button className="btn small" onClick={() => setFirst(later(first, 7))}>{text.say('next')}<Icon name="next" turn /></button></span></nav>
      <Loaded of={week}>{w => (
        <ul className="days">{[0, 1, 2, 3, 4, 5, 6].map(n => {
          const day = later(first, n)
          const [start, end] = [midnight(day), midnight(later(day, 1))]
          const here = w.uses.filter(u => u.from < end && u.to > start).map(u => ({ ...u, from: u.from > start ? u.from : start, to: u.to < end ? u.to : end }))
          const part = (utc: string) => ((Date.parse(`${utc}Z`) - Date.parse(`${start}Z`)) / (Date.parse(`${end}Z`) - Date.parse(`${start}Z`))) * 100
          return (
            <li key={day}><b>{text.date(day)}</b>
              <span className="track" aria-hidden="true">{here.map((u, i) => <i key={i} style={{ insetInlineStart: `${part(u.from)}%`, inlineSize: `${part(u.to) - part(u.from)}%` }} />)}</span>
              {here.length === 0 ? <span className="quiet">{text.say('free_day')}</span> : <ul>{here.map((u, i) => (
                <li key={i}><bdi dir="ltr">{clock(u.from, day)}–{clock(u.to, day)}</bdi> {u.id ? <Link to={`/e/${u.entity}/${u.id}`}>{named(u)}</Link> : named(u)}</li>
              ))}</ul>}
            </li>
          )
        })}</ul>
      )}</Loaded>
    </div>
  )
}

interface Change { at: string; username: string; action: string; changes: Record<string, [Value, Value]> }

function Changes({ entity, record }: { entity: string; record: Detail }) {
  const { meta, text } = useApp()
  const e = meta.entities[entity]!
  const lines = useLoaded(() => api<Change[]>('GET', `records/${entity}/${record.id}/audit`), String(record.version))
  const named = (n: string) => (e.fields[n] ? text.label(e.fields[n]) : n === 'sys_state' ? text.say('state') : text.maybe(n))
  const words = (n: string, v: Value) => (e.fields[n] ? text.show(e.fields[n], v, v === record.values[n] ? record.labels[n] : '') : n === 'sys_state' && v ? (e.workflow?.states[String(v)] ? text.label(e.workflow.states[String(v)]!) : String(v)) : String(v ?? ''))
  return (
    <Loaded of={lines}>{all => (
      <ol className="trail">{all.map((a, i) => (
        <li key={i}><b>{e.workflow?.transitions[a.action] ? text.label(e.workflow.transitions[a.action]!) : text.maybe(a.action)}</b> · <span dir="auto">{a.username}</span> · <span className="quiet">{text.time(a.at)}</span>
          <ul>{Object.entries(a.changes).filter(([, c]) => Array.isArray(c)).map(([n, [old, now]]) => (
            <li key={n}>{named(n)}: {words(n, old) && <><del dir="auto">{words(n, old)}</del>{' '}</>}<ins dir="auto">{words(n, now) || '–'}</ins></li>
          ))}</ul></li>
      ))}</ol>
    )}</Loaded>
  )
}

interface Attached { id: number; name: string; version: number; bytes: number; username: string; at: string }

const base64 = (file: File) => new Promise<string>((done, failed) => {
  const reader = new FileReader()
  reader.onload = () => done(String(reader.result).split(',')[1] ?? '')
  reader.onerror = () => failed(reader.error)
  reader.readAsDataURL(file)
})

function Files({ entity, id, may }: { entity: string; id: number; may: boolean }) {
  const { text } = useApp()
  const address = `records/${entity}/${id}/files`
  const files = useLoaded(() => api<Attached[]>('GET', address), address)
  const work = useWork()
  const size = (n: number) => (n < 1024 * 1024 ? `${text.amount(Math.ceil(n / 1024))} KB` : `${text.amount(Math.round(n / 104857.6) / 10)} MB`)
  return (
    <>
      <Loaded of={files}>{all => (all.length === 0 ? <Empty icon="file">{text.say('nothing')}</Empty> : <ul className="list">{all.map(f => (
        <li key={f.id}><Icon name="file" /><div><a href={`/api/${address}/${f.id}`} download={f.name} dir="auto">{f.name}</a> <small>{text.say('version', { n: f.version })} · {size(f.bytes)} · {f.username} · {text.time(f.at)}</small></div></li>
      ))}</ul>)}</Loaded>
      {may && <Labelled label={text.say('add_file')} help={text.say('file_help')}>{tie => (
        <input {...tie} type="file" disabled={work.busy} accept=".pdf,.png,.jpg,.jpeg,.docx,.xlsx,.csv,.txt" onChange={e => {
          const input = e.target
          const file = input.files?.[0]
          if (file) void work.run(async () => files.set(await api('POST', address, { name: file.name, content: await base64(file) }))).finally(() => { input.value = '' })
        }} />
      )}</Labelled>}
      <Failure error={work.error} />
    </>
  )
}
