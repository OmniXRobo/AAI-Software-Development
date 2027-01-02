import { type CSSProperties, useEffect, useRef, useState } from 'react'
import { api, asked, query } from './api'
import { Files as FileMenu, Grid, recordTitle, START, writeAsk } from './grid'
import { Facts } from './compose'
import { Table } from './desk'
import { Choose } from './inputs'
import { iconOf } from './look'
import { Empty, Head, Icon, Labelled, Link, Loaded, useLoaded, useWork } from './parts'
import { go } from './route'
import { useApp, type Text } from './text'
import type { Ask, Behind, Detail, Labels, Meta, Page, Report, ReportRows, Scope, Value } from './types'

interface Task { entity: string; id: number; title: string; action: string; by: string; since: string; state?: string | null }
interface OpenAlert extends Labels { key: string; entity: string; id: number; title: string; since: string }
interface Board { alerts?: OpenAlert[]; tasks: Task[]; reports: ReportRows[]; notes: number }
export interface Note { id: number; at: string; entity: string; record_id: number; message: string; message_ar: string; seen: boolean }

/** The name of a filter: a table, or a text, the state or the number of a table. */
function filterName(meta: Meta, text: Text, name: string): string {
  const [n = '', f = ''] = name.split('.')
  const e = meta.entities[n]
  return !e ? name : !f ? text.label(e) : f === 'sys_state' ? `${text.label(e)}: ${text.say('state')}` : f === 'sys_number' ? `${text.label(e)}: ${text.say('number')}` : e.fields[f] ? text.label(e.fields[f]!) : name
}

/** The filters above reports: a record of the tables that the blueprint names, words of a table, and the days from and to. They stay in the address. */
function ScopeBar({ scope, onScope, of, without = '' }: { of: Report[]; scope: Scope; onScope: (scope: Scope) => void; without?: string }) {
  const { meta, text } = useApp()
  const all = (meta.report_filters ?? []).filter(n => n !== without)
  const names = all.filter(n => !n.includes('.'))
  const [more, setMore] = useState(false)
  const momentary = of.some(r => r.momentary)
  const lists = useLoaded(() => Promise.all(names.map(n => api<Page>('GET', `records/${n}${asked({ size: 200 })}`))), names.join())
  if (!all.length && !without) return null
  // Six filters fit into two lines. The others open with a button, and always when one of them is in use.
  // On a phone they all open with the button, so that the figures come first.
  const small = typeof matchMedia === 'function' && matchMedia('(max-width: 40rem)').matches && all.length > 1
  const few = small ? [] : all.length > 7 ? all.slice(0, 4) : all
  const hidden = all.filter(n => !few.includes(n))
  const used = hidden.filter(n => scope[n]).length
  const shown = more || used > 0 ? all : few
  const set = (name: string, value: string) => onScope(Object.fromEntries(Object.entries({ ...scope, [name]: value }).filter(([, v]) => v !== '')))
  return (
    <Loaded of={lists}>{rows => (
      <div className="toolbar scope" role="group" aria-label={text.say('filter')}>
        {names.map((n, i) => shown.includes(n) && (
          <Labelled key={n} label={text.label(meta.entities[n]!)}>{tie => (rows[i]!.total > rows[i]!.items.length ? <Finder tie={tie} entity={n} value={scope[n] ?? ''} onPick={v => set(n, v)} />
            : <select {...tie} value={scope[n] ?? ''} onChange={e => set(n, e.target.value)}><option value="">{text.say('everything')}</option>
              {rows[i]!.items.map(r => <option key={r.id} value={r.id}>{recordTitle(meta.entities[n]!, r, text)}</option>)}</select>
          )}</Labelled>
        ))}
        {shown.filter(n => n.includes('.')).map(n => {
          const [table = '', field = ''] = n.split('.')
          const e = meta.entities[table]!
          const known: [string, string][] = field === 'sys_state' ? Object.entries(e.workflow?.states ?? {}).map(([k, s]) => [k, text.label(s)]) : (e.fields[field]?.values ?? []).map(v => [String(v.value), text.label(v)])
          return <Labelled key={n} label={filterName(meta, text, n)}>{tie => (known.length
            ? <select {...tie} value={scope[n] ?? ''} onChange={x => set(n, x.target.value)}><option value="">{text.say('everything')}</option>{known.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</select>
            : <input {...tie} key={scope[n] ?? ''} defaultValue={scope[n] ?? ''} maxLength={200} dir="auto" autoComplete="off" onBlur={x => x.target.value.trim() !== (scope[n] ?? '') && set(n, x.target.value.trim())} onKeyDown={x => x.key === 'Enter' && x.currentTarget.blur()} />)}</Labelled>
        })}
        {momentary && <Labelled label={text.say('at_moment')}>{tie => <input {...tie} type="datetime-local" value={scope.at ?? ''} onChange={e => set('at', e.target.value)} />}</Labelled>}
        {(!small || more || used > 0 || scope.from || scope.to) && (['from', 'to'] as const).map(n => <Labelled key={n} label={text.say(n === 'to' ? 'to_day' : 'from')}>{tie => <input {...tie} type="date" value={scope[n] ?? ''} onChange={e => set(n, e.target.value)} />}</Labelled>)}
        {hidden.length > 0 && used === 0 && <button type="button" className="btn plain" aria-expanded={more} onClick={() => setMore(!more)}><Icon name="filter" />{text.say(more ? 'fewer_filters' : 'more_filters', { n: hidden.length })}</button>}
        {Object.keys(scope).some(n => n !== without) && <button className="btn plain" onClick={() => onScope(without && scope[without] ? { [without]: scope[without]! } : {})}><Icon name="close" />{text.say('clear')}</button>}
      </div>
    )}</Loaded>
  )
}

/** One record of a long table, found by typing. */
function Finder({ tie, entity, value, onPick }: { tie: { id: string }; entity: string; value: string; onPick: (id: string) => void }) {
  const { meta, text } = useApp()
  const e = meta.entities[entity]!
  const name = useLoaded(async () => (value ? recordTitle(e, await api<Detail>('GET', `records/${entity}/${value}`), text) : ''), `${entity}/${value}`)
  return <Choose tie={tie} path="" parents={{}} closed={false} label={name.data ?? ''} value={value ? Number(value) : null} onChange={v => onPick(v === null ? '' : String(v))}
    load={async q => (await api<Page>('GET', `records/${entity}${asked({ q, size: 20 })}`)).items.map(r => ({ id: r.id, label: recordTitle(e, r, text) }))} />
}

function readScope(at: URL): Scope {
  try {
    return JSON.parse(at.searchParams.get('scope') ?? '{}') as Scope
  } catch {
    return {}
  }
}

const inAddress = (scope: Scope) => (Object.keys(scope).length ? JSON.stringify(scope) : '')

/** The records behind a report or behind one of its groups. */
const behindOf = (entity: string, behind: Behind) => `/e/${entity}${query({ table: writeAsk({ ...START, behind }) })}`

/** Filters that a report cannot follow are named, so nobody reads its number wrongly. */
function Left({ of }: { of: ReportRows }) {
  const { meta, text } = useApp()
  if (!of.left?.length) return null
  return <small className="quiet">{text.say('not_followed', { n: of.left.map(n => (n === 'from' ? text.say('from') : n === 'to' ? text.say('to_day') : n === 'at' ? text.say('at_moment') : filterName(meta, text, n))).join(', ') })}</small>
}

/** The first page, or one of the dashboards: what waits for this person, alerts, figures and charts. Everything comes from the records this person may see. */
export function HomePage({ at, on = '' }: { at: URL; on?: string }) {
  const { meta, text } = useApp()
  const scope = readScope(at)
  const address = `dashboard${query({ on, scope: inAddress(scope) })}`
  const mine = meta.dashboards?.find(d => d.key === on)
  const about = mine?.about && meta.entities[mine.about] ? mine.about : ''
  const open = !about || Boolean(scope[about])
  const board = useLoaded(async (): Promise<Board> => (open ? await api<Board>('GET', address) : { tasks: [], reports: [], notes: 0 }), address)
  const again = useRef(board.again)
  again.current = board.again
  useEffect(() => {
    const timer = setInterval(() => void again.current(), 60000)
    return () => clearInterval(timer)
  }, [])
  const turn = (next: Scope) => go(`${at.pathname}${query({ scope: inAddress(next) })}`, true)
  const flows = Object.entries(meta.entities).filter(([, e]) => e.can.create && !e.screen.hidden)
    .sort(([, a], [, b]) => Number(Boolean(b.workflow)) - Number(Boolean(a.workflow)) || Object.keys(b.fields).length - Object.keys(a.fields).length)
  return (
    <>
      {mine
        ? <Head title={text.label(mine)} crumbs={[['/', text.say('home')], ['', text.say('dashboards')]]} />
        : <Head title={text.say('hello', { n: meta.person.name })} note={text.language === 'ar' ? meta.name_ar : meta.name}>
          {flows.slice(0, 3).map(([n, e], i) => <Link key={n} to={`/e/${n}/new`} className={`btn${i ? '' : ' primary'}`}><Icon name="plus" />{text.say('add')}: {text.label(e)}</Link>)}
        </Head>}
      {!mine && meta.person.admin && meta.person.roles.length === 0 && (
        <div className="banner info"><Icon name="info" /><div><p>{text.say('admin_only')}</p><p className="actions"><Link to="/people" className="btn">{text.say('people')}</Link></p></div></div>
      )}
      {about && <section className="card stack about"><Labelled label={text.label(meta.entities[about]!)}>{tie => <Finder tie={tie} entity={about} value={scope[about] ?? ''} onPick={v => turn(Object.fromEntries(Object.entries({ ...scope, [about]: v }).filter(([, x]) => x !== '')))} />}</Labelled>
        {open ? <><Facts entity={about} id={Number(scope[about])} fields={mine!.facts?.length ? mine!.facts : meta.entities[about]!.screen.columns} /><p><Link className="btn small" to={`/e/${about}/${scope[about]}`}>{text.say('open_record')}</Link></p></>
          : <Empty icon={iconOf(about)}>{text.say('choose_about', { n: text.label(meta.entities[about]!) })}</Empty>}</section>}
      {open && <ScopeBar of={Object.values(meta.reports).filter(r => r.dashboard && (r.on ?? '') === on)} scope={scope} onScope={turn} without={about} />}
      <Loaded of={board}>{b => {
        const known = b.reports.filter(r => meta.reports[r.key])
        const figures = known.filter(r => meta.reports[r.key]!.chart === 'figure')
        const charts = known.filter(r => meta.reports[r.key]!.chart !== 'figure')
        return (
          <>
            {figures.length > 0 && <div className="kpis">{figures.map((r, i) => {
              const of = meta.reports[r.key]!
              return (
                <Link key={r.key} to={behindOf(of.entity, { report: r.key, scope })} className={`card kpi${i ? '' : ' lead'}`}>
                  <span className="name"><Icon name={iconOf(of.entity)} />{text.label(of)}</span><strong><Amount report={r.key} value={r.rows[0]?.value ?? '0'} /></strong><Left of={r} /></Link>
              )
            })}</div>}
            <div className={charts.length && !mine ? 'cols wide-start' : 'stack'}>
              {charts.length > 0 && <div className={charts.length > 1 ? 'cols even' : 'stack'}>{charts.map(r => (
                <section key={r.key} className="card"><header><h2><Link to={`/r/${r.key}${query({ scope: inAddress(scope) })}`}>{text.label(meta.reports[r.key]!)}</Link></h2></header><Chart data={r} scope={scope} /><Left of={r} /></section>
              ))}</div>}
              {!mine && <div className="stack">
                {meta.alerts && <section className="card"><header><h2>{text.say('alerts')}</h2>{b.alerts!.length > 0 && <span className="count">{b.alerts!.length}</span>}</header>
                  {b.alerts!.length === 0 ? <Empty icon="done">{text.say('nothing')}</Empty> : <ul className="list">{b.alerts!.map(a => (
                    <li key={`${a.key}${a.id}`} className="fresh"><span className="avatar" aria-hidden="true"><Icon name="bell" /></span><div><Link to={`/e/${a.entity}/${a.id}`}>{text.label(a)}: <span dir="auto">{a.title}</span></Link>
                      <small>{text.say('since', { n: text.time(a.since) })}</small></div></li>
                  ))}</ul>}
                </section>}
                <section className="card"><header><h2>{text.say('tasks')}</h2>{b.tasks.length > 0 && <span className="count">{b.tasks.length}</span>}</header>
                  {b.tasks.length === 0 ? <Empty icon="done">{text.say('no_tasks')}</Empty> : <ul className="list">{b.tasks.map(t => {
                    const e = meta.entities[t.entity]
                    const step = t.state ? e?.workflow?.states[t.state] : e?.workflow?.transitions[t.action]
                    return <li key={`${t.entity}${t.id}`}><span className="avatar" aria-hidden="true"><Icon name={iconOf(t.entity)} /></span><div><Link to={`/e/${t.entity}/${t.id}`}>{e ? text.label(e) : t.entity}: <span dir="auto">{t.title}</span></Link>
                      <small>{step ? text.label(step) : t.action} · {text.say('by', { n: t.by })} · {text.say('since', { n: text.time(t.since) })}</small></div></li>
                  })}</ul>}
                </section>
              </div>}
            </div>
          </>
        )
      }}</Loaded>
      {open && about && (mine!.show ?? []).filter(s => meta.entities[s.entity]).map(s => <section key={s.entity} className="card"><header><h2>{text.plural(meta.entities[s.entity]!)}</h2></header><Table entity={s.entity} link={s.link} id={Number(scope[about])} columns={s.columns} /></section>)}
    </>
  )
}

function Amount({ report, value }: { report: string; value: string }) {
  const { meta, text } = useApp()
  const r = meta.reports[report]!
  const f = meta.entities[r.entity]?.fields[r.field]
  return <>{f ? text.amount(value, f.scale, f.format === 'currency') : text.amount(value)}</>
}

/** One bar for each group, all in one colour, with its amount written beside it. The same numbers are there as a table. */
export function Chart({ data, scope = {}, table = false }: { data: ReportRows; scope?: Scope; table?: boolean }) {
  const { meta, text } = useApp()
  const r = meta.reports[data.key]!
  const e = meta.entities[r.entity]!
  const f = e.fields[r.group_by]
  const [asTable, setAsTable] = useState(table || r.chart === 'table')
  const named = (group: Value, label: string) => {
    if (group === null) return text.say('none_value')
    if (r.group_by === 'sys_state') return e.workflow?.states[String(group)] ? text.label(e.workflow.states[String(group)]!) : String(group)
    return f && !r.by ? text.show(f, group, label) : label
  }
  const rows = data.rows.map(x => ({ to: behindOf(r.entity, { report: data.key, group: x.group === null ? '' : String(x.group), scope }), name: named(x.group, x.label), value: x.value, size: Number(x.value) }))
  const most = Math.max(0, ...rows.map(x => Math.abs(x.size)))
  const total = ['count', 'sum'].includes(r.measure) && rows.every(x => x.size >= 0) ? rows.reduce((sum, x) => sum + x.size, 0) : 0
  if (!rows.length) return <p className="quiet">{text.say('nothing')}</p>
  const several = new Set(data.rows.map(x => x.group)).size > 1
  if (r.measure === 'person_days') return (
    <table><thead><tr>{several && <th scope="col">{text.say('whose_days')}</th>}<th scope="col">{text.say('kind')}</th><th scope="col" className="end">{text.say('days')} {data.year}</th>{several && <th scope="col" className="end">{text.say('days_allowed')}</th>}<th scope="col" className="end">{text.say('days_open')}</th></tr></thead>
      <tbody>{data.rows.map(x => <tr key={`${x.group} ${x.kind}`}>{several && <td dir="auto">{x.label}</td>}<td>{text.language === 'ar' ? x.kind_ar : x.kind}</td><td className="end">{text.amount(String(x.value))}{!several && x.allowed != null && ` / ${text.amount(String(x.allowed))}`}</td>{several && <td className="end">{x.allowed == null ? '' : text.amount(String(x.allowed))}</td>}<td className="end"><strong>{x.left == null ? '' : text.amount(String(x.left))}</strong></td></tr>)}</tbody></table>
  )
  if (r.measure === 'days') return (
    <table><thead><tr><th scope="col">{text.label(e)}</th><th scope="col">{text.say('state')}</th><th scope="col" className="end">{text.say('days')}</th></tr></thead>
      <tbody>{data.rows.map(x => <tr key={`${x.group} ${x.state}`}><td dir="auto"><Link to={`/e/${r.entity}/${x.group}`}>{x.label}</Link></td><td>{e.workflow?.states[x.state ?? ''] ? text.label(e.workflow.states[x.state!]!) : x.state}</td><td className="end">{text.amount(x.value)}</td></tr>)}</tbody></table>
  )
  return (
    <>
      {asTable
        ? <table><thead><tr><th scope="col">{f ? text.label(f) : r.group_by ? text.say('state') : ''}</th><th scope="col" className="end">{text.label(r)}</th>{total > 0 && <th scope="col" className="end">{text.say('share')}</th>}</tr></thead>
            <tbody>{rows.map((x, i) => <tr key={i}><td dir="auto"><Link to={x.to}>{x.name}</Link></td><td className="end"><Amount report={data.key} value={x.value} /></td>{total > 0 && <td className="end">{text.amount(String(Math.round((x.size / total) * 1000) / 10))} %</td>}</tr>)}</tbody></table>
        : r.by && rows.length > 7 && rows.every(x => x.size >= 0)
          // a run of days or months reads from left to right as columns; the axis names the first, the last and a few between
          ? <ol className="columns" style={{ '--n': rows.length } as CSSProperties}>{rows.map((x, i) => {
              const step = Math.ceil(rows.length / 5), near = rows.length - 1 - i
              return <li key={i}><Link to={x.to} aria-label={`${x.name}: ${x.value}`}><b>{rows.length < 32 && x.size > 0 ? <Amount report={data.key} value={x.value} /> : ''}</b><i style={{ blockSize: `${most ? (x.size / most) * 100 : 0}%` }} /></Link><small dir="ltr">{i % step === 0 && (near >= step / 2 || near === 0) ? x.name.replace(/^\d{4}-/, '') : ''}</small></li>
            })}</ol>
          : <ul className="bars">{rows.map((x, i) => (
            <li key={i}><Link to={x.to}><span dir="auto">{x.name}</span></Link><span className="track"><i style={{ inlineSize: `${most ? (Math.abs(x.size) / most) * 100 : 0}%` }} className={x.size < 0 ? 'below' : ''} /></span><b><Amount report={data.key} value={x.value} /></b></li>
          ))}</ul>}
      {r.chart === 'bar' && <label className="check quiet as-table"><input type="checkbox" checked={asTable} onChange={() => setAsTable(!asTable)} />{text.say('table')}</label>}
    </>
  )
}

export function ReportPage({ report, at }: { report: string; at: URL }) {
  const { meta } = useApp()
  return meta.reports[report]!.chart === 'list' ? <ListReport report={report} /> : <Figures report={report} at={at} />
}

/** A report that lists records. The server adds its conditions; everybody can filter further. */
function ListReport({ report }: { report: string }) {
  const { meta, text } = useApp()
  const r = meta.reports[report]!
  const [ask, setAsk] = useState<Ask>({ ...START, behind: { report, scope: {} }, columns: r.columns ?? [], sort: r.sort ?? '', dir: r.sort ? (r.descending ? 'desc' : 'asc') : '' })
  return (
    <>
      <Head title={text.label(r)} crumbs={[['/', text.say('home')], ['', text.say('reports')]]} />
      <ScopeBar of={[r]} scope={ask.behind!.scope} onScope={scope => setAsk({ ...ask, page: 1, behind: { report, scope } })} />
      <Grid entity={r.entity} ask={ask} onAsk={next => setAsk({ ...next, behind: next.behind ?? ask.behind! })} report={report} />
    </>
  )
}

function Figures({ report, at }: { report: string; at: URL }) {
  const { meta, text } = useApp()
  const r = meta.reports[report]!
  const scope = readScope(at)
  const given = { scope: inAddress(scope) }
  const data = useLoaded(() => api<ReportRows>('GET', `reports/${report}${query(given)}`), report + given.scope)
  return (
    <>
      <Head title={text.label(r)} crumbs={[['/', text.say('home')], ['', text.say('reports')]]}><FileMenu address={`reports/${report}/export`} given={given} /><button className="btn" onClick={() => window.print()}><Icon name="print" />{text.say('print')}</button></Head>
      <ScopeBar of={[r]} scope={scope} onScope={next => go(`${at.pathname}${query({ scope: inAddress(next) })}`, true)} />
      <section className="card"><Loaded of={data}>{d => <>{r.chart === 'figure' ? <p className="kpi"><strong><Amount report={report} value={d.rows[0]?.value ?? '0'} /></strong></p> : <Chart key={report} data={d} scope={scope} />}<Left of={d} /></>}</Loaded></section>
    </>
  )
}

export function NotesPage({ onSeen }: { onSeen: () => void }) {
  const { meta, text } = useApp()
  const notes = useLoaded(() => api<Note[]>('GET', 'notes'), 'notes')
  const work = useWork()
  return (
    <>
      <Head title={text.say('messages')} crumbs={[['/', text.say('home')]]} />
      <Loaded of={notes}>{all => (all.length === 0 ? <section className="card"><Empty icon="inbox">{text.say('no_messages')}</Empty></section> : (
        <section className="card stack">
          <ul className="list">{all.map(n => (
            <li key={n.id} className={n.seen ? '' : 'fresh'}><Icon name={n.seen ? 'mail' : 'bell'} /><div>{meta.entities[n.entity] ? <Link to={`/e/${n.entity}/${n.record_id}`}>{text.language === 'ar' ? n.message_ar : n.message}</Link> : n.entity === 'sys_defects' ? <Link to="/defects">{text.language === 'ar' ? n.message_ar : n.message}</Link> : n.message} <small>{text.time(n.at)}</small></div></li>
          ))}</ul>
          {all.some(n => !n.seen) && <div className="row end"><button className="btn" disabled={work.busy} onClick={() => work.run(async () => {
            await api('POST', 'notes/seen')
            await notes.again()
            onSeen()
          })}><Icon name="check" />{text.say('seen')}</button></div>}
        </section>
      ))}</Loaded>
    </>
  )
}
