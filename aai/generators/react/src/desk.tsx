import { useEffect, useState } from 'react'
import { api, intention, query } from './api'
import { Facts, Said } from './compose'
import { recordTitle } from './grid'
import { iconOf, tone } from './look'
import { Plan } from './map'
import { Empty, Failure, Head, Icon, Link, Loaded, State, useLoaded, useWork } from './parts'
import { Decide, Form, sure, type StepValues } from './record'
import { go, useRoute } from './route'
import { useApp } from './text'
import type { Comparing, Desk, Detail, Entity, Page, Row, Value, Values } from './types'

/** A page for one kind of work: what waits on the start side, everything about the chosen record beside it, and the buttons for this work only. */
export function DeskPage({ desk: d }: { desk: Desk }) {
  const { meta, text, tell } = useApp()
  const at = useRoute()
  const e = meta.entities[d.entity]!
  const [q, setQ] = useState(at.searchParams.get('q') ?? '')
  const [page, setPage] = useState(1)
  const list = useLoaded(() => api<Page>('GET', `records/${d.entity}${query({ desk: d.key, q, page: String(page), size: '20' })}`), `${d.key}/${q}/${page}`)
  const chosen = Number(at.searchParams.get('id')) || null
  const pick = (id: number | null) => go(`${at.pathname}${query({ q, id: id ? String(id) : '' })}`, true)
  // Beside the list there is room for the first entry; on a phone the list comes first.
  const first = list.data?.items[0]?.id
  useEffect(() => {
    if (!chosen && first && window.matchMedia?.('(min-width: 62.01rem)').matches) go(`${at.pathname}${query({ q, id: String(first) })}`, true)
  }, [chosen, first])
  const note = text.language === 'ar' ? d.note_ar : d.note
  return (
    <>
      <Head title={text.label(d)} crumbs={[['/', text.say('home')], ['', text.language === 'ar' ? d.group_ar || text.say('work') : d.group || text.say('work')]]} note={note} />
      <div className="desk">
        <section className="card flush queue" aria-label={text.say('waiting_list')}>
          <form role="search" className="pad" onSubmit={x => {
            x.preventDefault()
            setPage(1)
            setQ(String(new FormData(x.currentTarget).get('q') ?? '').trim())
          }}><span className="with"><Icon name="search" /><input name="q" className="input" type="search" dir="auto" aria-label={text.say('search')} placeholder={text.say('desk_search')} defaultValue={q} onChange={x => x.target.value === '' && setQ('')} /></span></form>
          <Loaded of={list}>{l => (
            <>
              {l.items.length === 0 ? <Empty icon="done">{text.say(q ? 'nothing_found' : 'nothing_waits')}</Empty> : <ul className="cards-list">{l.items.map(r => (
                <li key={r.id}><button type="button" aria-pressed={r.id === chosen} onClick={() => pick(r.id)}>
                  <span className="row apart"><b dir="auto">{recordTitle(e, r, text)}</b><State entity={d.entity} state={r.state} /></span>
                  <span className="bits">{d.columns.filter(n => e.fields[n] && !e.title.includes(n) && text.show(e.fields[n]!, r.values[n] ?? null, r.labels[n])).map(n => <span key={n}><small>{text.label(e.fields[n]!)}</small> <bdi>{text.show(e.fields[n]!, r.values[n] ?? null, r.labels[n])}</bdi></span>)}</span>
                </button></li>
              ))}</ul>}
              <nav className="pager" aria-label={text.say('waiting_list')}><span role="status">{text.say('total', { n: text.amount(l.total) })}</span>{l.total > l.size && <span className="row">
                <button className="btn small" disabled={page <= 1} onClick={() => setPage(page - 1)}><Icon name="back" turn />{text.say('previous')}</button>
                <button className="btn small" disabled={page * l.size >= l.total} onClick={() => setPage(page + 1)}>{text.say('next')}<Icon name="next" turn /></button></span>}</nav>
            </>
          )}</Loaded>
        </section>
        {chosen ? <Chosen key={`${d.key}/${chosen}`} desk={d} id={chosen} onDone={said => {
          tell(said)
          void list.again().then(() => pick(null)) // the new list first, so that the next entry is chosen and not the finished one
        }} /> : <section className="card"><Empty icon={iconOf(d.icon || d.entity)}>{text.say('choose_one')}</Empty></section>}
      </div>
    </>
  )
}

function Chosen({ desk: d, id, onDone }: { desk: Desk; id: number; onDone: (said: string) => void }) {
  const { meta, text } = useApp()
  const e = meta.entities[d.entity]!
  const record = useLoaded(() => api<Detail>('GET', `records/${d.entity}/${id}`), `${d.entity}/${id}`)
  const [action, setAction] = useState('')
  const work = useWork()
  return (
    <Loaded of={record}>{r => {
      const flow = e.workflow
      const steps = d.actions.filter(a => r.can.actions.includes(a))
      const act = (a: string, comment = '', to = '', more: StepValues = {}) => work.run(async () => {
        await api('POST', `records/${d.entity}/${id}/actions/${a}`, { version: r.version, comment, to, ...more }, more.values || more.code ? intention() : `${d.entity}-${id}-${r.version}-${a}`)
        setAction('')
        onDone(`${text.label(flow!.transitions[a]!)}: ${recordTitle(e, r, text)}`)
      })
      const up = Object.entries(e.fields).find(([, f]) => f.cascade)
      const trip = meta.map?.entity === d.entity ? id : up && meta.map?.entity === up[1].to ? Number(r.values[up[0]]) : null
      const compare = (meta.compare ?? []).find(c => c.entity === d.entity || c.entity === up?.[1].to)
      const own = d.record && meta.entities[d.record.entity] ? d.record : null
      const facts = d.facts.length ? d.facts : e.screen.columns
      return (
        <div className="stack chosen">
          <section className="card stack">
            <header><h2 dir="auto">{recordTitle(e, r, text)}</h2><State entity={d.entity} state={r.state} /></header>
            <dl className="facts compact">{facts.filter(n => e.fields[n]).map(n => <div key={n}><dt>{text.label(e.fields[n]!)}</dt><dd><Shown entity={e} row={r} name={n} /></dd></div>)}</dl>
            {Object.entries(d.above ?? {}).map(([n, names]) => (e.fields[n] && r.values[n] ? <Facts key={n} entity={e.fields[n]!.to} id={Number(r.values[n])} fields={names} /> : null))}
            {!action && work.error && (work.error.problems.length ? <div role="alert" className="banner bad"><Icon name="error" /><ul className="plain">{work.error.problems.map((p, i) => <li key={i}><Said problem={p} /></li>)}</ul></div> : <Failure error={work.error} />)}
            {(steps.length > 0 || !own) && <footer className="row">
              {steps.map((a, i) => <button key={a} className={`btn${tone(a) === 'bad' ? ' danger' : i ? '' : ' primary'}`} disabled={work.busy} onClick={() => {
                work.forget()
                const t = flow!.transitions[a]!
                if (t.comment || t.code || t.fields?.length || ['approve', 'reject'].includes(a)) setAction(a)
                else void act(a)
              }}>{text.label(flow!.transitions[a]!)}</button>)}
              {steps.length === 0 && <span className="quiet">{text.say('only_look')}</span>}
              <Link className="btn plain" to={`/e/${d.entity}/${id}`}>{text.say('open_record')}</Link>
            </footer>}
          </section>
          {own && <section className="card"><header><h2>{text.language === 'ar' ? own.label_ar : own.label}</h2></header>{meta.compose?.[own.entity] ? <p><Link className="btn primary" to={`/e/${own.entity}/new${query({ of: own.link, id: String(id) })}`}><Icon name="edit" />{text.language === 'ar' ? own.label_ar : own.label}</Link></p>
            : <Written desk={own} id={id} title={recordTitle(e, r, text)} onDone={onDone} />}</section>}
          {compare && d.compare && <section className="card"><header><h2>{text.say('comparison')}</h2></header><Comparison of={compare} id={compare.entity === d.entity ? id : Number(r.values[up![0]])} /></section>}
          {d.show.map(s => <section key={s.entity} className="card"><header><h2>{text.plural(meta.entities[s.entity]!)}</h2></header><Table entity={s.entity} link={s.link} id={s.of ? Number(r.values[s.of]) : id} columns={s.columns} /></section>)}
          {trip && d.map && <section className="card"><header><h2>{text.label(meta.map!)}</h2></header><Plan trip={trip} /></section>}
          {action && <Decide title={text.label(flow!.transitions[action]!)} needsComment={Boolean(flow!.transitions[action]!.comment)} person={false} entity={d.entity} record={r} step={flow!.transitions[action]} error={work.error} busy={work.busy}
            onClose={() => setAction('')} onDone={(comment, to, more) => void act(action, comment, to, more)} />}
        </div>
      )
    }}</Loaded>
  )
}

/** The value of a field, as a link when it leads to another record. */
function Shown({ entity: e, row, name }: { entity: Entity; row: Row; name: string }) {
  const { meta, text } = useApp()
  const f = e.fields[name]!
  const words = text.show(f, row.values[name] ?? null, row.labels[name])
  return !words ? <>–</> : f.type === 'reference' && meta.entities[f.to] && !meta.entities[f.to]!.screen.hidden ? <Link to={`/e/${f.to}/${row.values[name]}`}><bdi>{words}</bdi></Link> : <span dir="auto">{words}</span>
}

/** The record that this work writes, such as a departure. Required times begin with now. */
function Written({ desk, id, title, onDone }: { desk: NonNullable<Desk['record']>; id: number; title: string; onDone: (said: string) => void }) {
  const { meta, text } = useApp()
  const e = meta.entities[desk.entity]!
  const now = new Date(Math.floor(Date.now() / 60000) * 60000).toISOString().slice(0, 19)
  const start: Values = Object.fromEntries(Object.entries(e.fields).filter(([, f]) => f.writable).map(([n, f]): [string, Value] => [n, n === desk.link ? id : f.default ?? (f.type === 'datetime' && f.required ? now : null)]))
  return <Form entity={desk.entity} fresh start={start} labels={{ [desk.link]: title }} fixed={[desk.link]} onCancel={() => onDone('')} save={async (values, key) => {
    await sure(text, more => api<Detail>('POST', `records/${desk.entity}`, { values: { ...values, [desk.link]: id }, ...more }, key))
    onDone(`${text.label(e)}: ${title}`)
  }} />
}

const under = (link: string, id: number) => JSON.stringify([{ field: link, op: '=', value: id }])

/** The lines of a record as a small table. */
export function Table({ entity, link, id, columns }: { entity: string; link: string; id: number; columns: string[] }) {
  const { meta, text } = useApp()
  const e = meta.entities[entity]!
  const rows = useLoaded(() => api<Page>('GET', `records/${entity}${query({ filter: under(link, id), size: '100', sort: e.screen.sort, dir: e.screen.descending ? 'desc' : 'asc' })}`), `${entity}/${id}`)
  const shown = (columns.length ? columns : e.screen.columns).filter(n => e.fields[n] && n !== link)
  return (
    <Loaded of={rows}>{l => (l.items.length === 0 ? <p className="quiet">{text.say('nothing')}</p> : (
      <div className="scroll" tabIndex={0} role="region" aria-label={text.plural(e)}><table className="cards"><thead><tr>{shown.map(n => <th key={n} scope="col">{text.label(e.fields[n]!)}</th>)}{e.workflow && <th scope="col">{text.say('state')}</th>}</tr></thead>
        <tbody>{l.items.map(r => <tr key={r.id}>{shown.map(n => <td key={n} data-label={text.label(e.fields[n]!)}><Shown entity={e} row={r} name={n} /></td>)}{e.workflow && <td data-label={text.say('state')}><State entity={entity} state={r.state} /></td>}</tr>)}</tbody></table></div>
    ))}</Loaded>
  )
}

const minutes = (a: Value | undefined, b: Value | undefined) => (a && b ? Math.round((Date.parse(`${b}Z`) - Date.parse(`${a}Z`)) / 60000) : null)

/** Planned, station and recorded times of every line beside each other. Each column keeps its own source; nothing is written over another. */
export function Comparison({ of: c, id }: { of: Comparing; id: number }) {
  const { meta, text } = useApp()
  const e = meta.entities[c.lines]!
  const rows = useLoaded(() => api<Page>('GET', `records/${c.lines}${query({ filter: under(c.link, id), size: '100', sort: c.order || 'id', dir: 'asc' })}`), `${c.lines}/${id}`)
  const plan = c.columns[0]!
  const late = (planned: Value | undefined, real: Value | undefined) => {
    const by = minutes(planned, real)
    return by === null ? null : <span className={`chip ${by > c.late ? 'bad' : by < 0 ? 'info' : 'good'}`}>{by === 0 ? text.say('on_time') : text.say(by > 0 ? 'late_by' : 'early_by', { n: text.span(Math.abs(by)) })}</span>
  }
  return (
    <Loaded of={rows}>{l => (l.items.length === 0 ? <p className="quiet">{text.say('nothing')}</p> : l.items.map(r => (
      <div key={r.id} className="compare"><h3 className="row"><span dir="auto">{text.label(e)} {c.order && r.values[c.order] ? text.amount(r.values[c.order] as number) : ''}: {c.title.filter(n => e.fields[n]).map(n => text.show(e.fields[n]!, r.values[n] ?? null, r.labels[n])).join(text.language === 'ar' ? ' ← ' : ' → ')}</span><State entity={c.lines} state={r.state} /></h3>
        <div className="scroll" tabIndex={0} role="region" aria-label={text.say('comparison')}><table><thead><tr><th scope="col">{text.say('time')}</th>{c.columns.map(x => <th key={x.key} scope="col">{text.label(x)}</th>)}</tr></thead><tbody>
          {(['from', 'to'] as const).map(end => <tr key={end}><th scope="row">{text.label(e.fields[plan[end]] ?? { label: end, label_ar: end })}</th>{c.columns.map(x => <td key={x.key}>{r.values[x[end]] ? text.time(String(r.values[x[end]])) : '–'} {x !== plan && late(r.values[plan[end]], r.values[x[end]])}</td>)}</tr>)}
          <tr><th scope="row">{text.say('duration')}</th>{c.columns.map(x => {
            const [own, planned] = [minutes(r.values[x.from], r.values[x.to]), minutes(r.values[plan.from], r.values[plan.to])]
            return <td key={x.key}>{own === null ? '–' : text.span(own)} {x !== plan && own !== null && planned !== null && own !== planned && <small>({own > planned ? '+' : '−'}{text.span(Math.abs(own - planned))})</small>}</td>
          })}</tr>
        </tbody></table></div></div>
    )))}</Loaded>
  )
}
