import { useState } from 'react'
import { api } from './api'
import { Files as FileMenu, Grid, START } from './grid'
import { iconOf } from './look'
import { Empty, Head, Icon, Link, Loaded, useLoaded, useWork } from './parts'
import { useApp } from './text'
import type { Ask, ReportRows, Value } from './types'

interface Task { entity: string; id: number; title: string; action: string; by: string; since: string }
interface Board { tasks: Task[]; reports: ReportRows[]; notes: number }
export interface Note { id: number; at: string; entity: string; record_id: number; message: string; message_ar: string; seen: boolean }

/** The first page: what waits for this person, the figures and the charts. Everything comes from the records this person may see. */
export function HomePage() {
  const { meta, text } = useApp()
  const board = useLoaded(() => api<Board>('GET', 'dashboard'), 'home')
  const flows = Object.entries(meta.entities).filter(([, e]) => e.can.create && !e.screen.hidden)
    .sort(([, a], [, b]) => Number(Boolean(b.workflow)) - Number(Boolean(a.workflow)) || Object.keys(b.fields).length - Object.keys(a.fields).length)
  return (
    <>
      <Head title={text.say('hello', { n: meta.person.name })} note={text.language === 'ar' ? meta.name_ar : meta.name}>
        {flows.slice(0, 3).map(([n, e], i) => <Link key={n} to={`/e/${n}/new`} className={`btn${i ? '' : ' primary'}`}><Icon name="plus" />{text.say('add')}: {text.label(e)}</Link>)}
      </Head>
      <Loaded of={board}>{b => {
        const known = b.reports.filter(r => meta.reports[r.key])
        const figures = known.filter(r => meta.reports[r.key]!.chart === 'figure')
        const charts = known.filter(r => meta.reports[r.key]!.chart !== 'figure')
        return (
          <>
            {figures.length > 0 && <div className="kpis">{figures.map((r, i) => {
              const of = meta.reports[r.key]!
              return (
                <Link key={r.key} to={of.measure === 'count' ? `/e/${of.entity}` : `/r/${r.key}`} className={`card kpi${i ? '' : ' lead'}`}>
                  <span className="name"><Icon name={iconOf(of.entity)} />{text.label(of)}</span><strong><Amount report={r.key} value={r.rows[0]?.value ?? '0'} /></strong></Link>
              )
            })}</div>}
            <div className={charts.length ? 'cols wide-start' : 'stack'}>
              {charts.length > 0 && <div className={charts.length > 1 ? 'cols even' : 'stack'}>{charts.map(r => (
                <section key={r.key} className="card"><header><h2><Link to={`/r/${r.key}`}>{text.label(meta.reports[r.key]!)}</Link></h2></header><Chart data={r} /></section>
              ))}</div>}
              <section className="card"><header><h2>{text.say('tasks')}</h2>{b.tasks.length > 0 && <span className="count">{b.tasks.length}</span>}</header>
                {b.tasks.length === 0 ? <Empty icon="done">{text.say('no_tasks')}</Empty> : <ul className="list">{b.tasks.map(t => {
                  const e = meta.entities[t.entity]
                  const step = e?.workflow?.transitions[t.action]
                  return <li key={`${t.entity}${t.id}`}><span className="avatar" aria-hidden="true"><Icon name={iconOf(t.entity)} /></span><div><Link to={`/e/${t.entity}/${t.id}`}>{e ? text.label(e) : t.entity}: <span dir="auto">{t.title}</span></Link>
                    <small>{step ? text.label(step) : t.action} · {text.say('by', { n: t.by })} · {text.say('since', { n: text.time(t.since) })}</small></div></li>
                })}</ul>}
              </section>
            </div>
          </>
        )
      }}</Loaded>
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
export function Chart({ data, table = false }: { data: ReportRows; table?: boolean }) {
  const { meta, text } = useApp()
  const r = meta.reports[data.key]!
  const e = meta.entities[r.entity]!
  const f = e.fields[r.group_by]
  const [asTable, setAsTable] = useState(table || r.chart === 'table')
  const named = (group: Value, label: string) => {
    if (group === null) return text.say('none_value')
    if (r.group_by === 'sys_state') return e.workflow?.states[String(group)] ? text.label(e.workflow.states[String(group)]!) : String(group)
    return f ? text.show(f, group, label) : label
  }
  const rows = data.rows.map(x => ({ name: named(x.group, x.label), value: x.value, size: Number(x.value) }))
  const most = Math.max(0, ...rows.map(x => Math.abs(x.size)))
  if (!rows.length) return <p className="quiet">{text.say('nothing')}</p>
  return (
    <>
      {asTable
        ? <table><thead><tr><th scope="col">{f ? text.label(f) : r.group_by ? text.say('state') : ''}</th><th scope="col" className="end">{text.label(r)}</th></tr></thead>
            <tbody>{rows.map((x, i) => <tr key={i}><td dir="auto">{x.name}</td><td className="end"><Amount report={data.key} value={x.value} /></td></tr>)}</tbody></table>
        : <ul className="bars">{rows.map((x, i) => (
            <li key={i}><span dir="auto">{x.name}</span><span className="track"><i style={{ inlineSize: `${most ? (Math.abs(x.size) / most) * 100 : 0}%` }} className={x.size < 0 ? 'below' : ''} /></span><b><Amount report={data.key} value={x.value} /></b></li>
          ))}</ul>}
      {r.chart === 'bar' && <label className="check quiet as-table"><input type="checkbox" checked={asTable} onChange={() => setAsTable(!asTable)} />{text.say('table')}</label>}
    </>
  )
}

export function ReportPage({ report }: { report: string }) {
  const { meta } = useApp()
  return meta.reports[report]!.chart === 'list' ? <ListReport report={report} /> : <Figures report={report} />
}

/** A report that lists records. Its own conditions stand in the filter, where everybody can see them and add more. */
function ListReport({ report }: { report: string }) {
  const { meta, text } = useApp()
  const r = meta.reports[report]!
  const [ask, setAsk] = useState<Ask>({ ...START, filter: r.where ?? [], columns: r.columns ?? [], sort: r.sort ?? '', dir: r.sort ? (r.descending ? 'desc' : 'asc') : '' })
  return (
    <>
      <Head title={text.label(r)} crumbs={[['/', text.say('home')], ['', text.say('reports')]]} />
      <Grid entity={r.entity} ask={ask} onAsk={setAsk} report={report} />
    </>
  )
}

function Figures({ report }: { report: string }) {
  const { meta, text } = useApp()
  const r = meta.reports[report]!
  const data = useLoaded(() => api<ReportRows>('GET', `reports/${report}`), report)
  return (
    <>
      <Head title={text.label(r)} crumbs={[['/', text.say('home')], ['', text.say('reports')]]}><FileMenu address={`reports/${report}/export`} /><button className="btn" onClick={() => window.print()}><Icon name="print" />{text.say('print')}</button></Head>
      <section className="card"><Loaded of={data}>{d => (r.chart === 'figure' ? <p className="kpi"><strong><Amount report={report} value={d.rows[0]?.value ?? '0'} /></strong></p> : <Chart key={report} data={d} />)}</Loaded></section>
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
            <li key={n.id} className={n.seen ? '' : 'fresh'}><Icon name={n.seen ? 'mail' : 'bell'} /><div>{meta.entities[n.entity] ? <Link to={`/e/${n.entity}/${n.record_id}`}>{text.language === 'ar' ? n.message_ar : n.message}</Link> : n.message} <small>{text.time(n.at)}</small></div></li>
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
