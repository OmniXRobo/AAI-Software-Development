import { useState } from 'react'
import { api } from './api'
import { Link, Loaded, useLoaded, useWork } from './parts'
import { useApp } from './text'
import type { ReportRows, Value } from './types'

interface Task { entity: string; id: number; title: string; action: string; by: string; since: string }
interface Board { tasks: Task[]; reports: ReportRows[]; notes: number }
export interface Note { id: number; at: string; entity: string; record_id: number; message: string; message_ar: string; seen: boolean }

export function HomePage() {
  const { meta, text } = useApp()
  const board = useLoaded(() => api<Board>('GET', 'dashboard'), 'home')
  return (
    <>
      <h1>{text.language === 'ar' ? meta.name_ar : meta.name}</h1>
      <Loaded of={board}>{b => {
        const figures = b.reports.filter(r => meta.reports[r.key]?.chart === 'figure')
        const charts = b.reports.filter(r => meta.reports[r.key] && meta.reports[r.key]!.chart !== 'figure')
        return (
          <>
            {figures.length > 0 && <div className="figures">{figures.map(r => (
              <Link key={r.key} to={`/r/${r.key}`} className="card figure"><span>{text.label(meta.reports[r.key]!)}</span><strong><Amount report={r.key} value={r.rows[0]?.value ?? '0'} /></strong></Link>
            ))}</div>}
            <section className="card"><h2>{text.say('tasks')}</h2>
              {b.tasks.length === 0 ? <p className="quiet">{text.say('no_tasks')}</p> : <ul className="files">{b.tasks.map(t => {
                const e = meta.entities[t.entity]
                const step = e?.workflow?.transitions[t.action]
                return <li key={`${t.entity}${t.id}`}><Link to={`/e/${t.entity}/${t.id}`}>{e ? text.label(e) : t.entity}: <span dir="auto">{t.title}</span></Link>{' '}
                  <span className="quiet">{step ? text.label(step) : t.action} · {text.say('by', { n: t.by })} · {text.say('since', { n: text.time(t.since) })}</span></li>
              })}</ul>}
            </section>
            <div className="charts">{charts.map(r => <section key={r.key} className="card"><h2><Link to={`/r/${r.key}`}>{text.label(meta.reports[r.key]!)}</Link></h2><Chart data={r} /></section>)}</div>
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
        ? <table><thead><tr><th scope="col">{f ? text.label(f) : r.group_by ? text.say('state') : ''}</th><th scope="col" className="amount">{text.label(r)}</th></tr></thead>
            <tbody>{rows.map((x, i) => <tr key={i}><td dir="auto">{x.name}</td><td className="amount"><Amount report={data.key} value={x.value} /></td></tr>)}</tbody></table>
        : <ul className="bars">{rows.map((x, i) => (
            <li key={i}><span dir="auto">{x.name}</span><span className="track"><i style={{ inlineSize: `${most ? (Math.abs(x.size) / most) * 100 : 0}%` }} className={x.size < 0 ? 'below' : ''} /></span><b><Amount report={data.key} value={x.value} /></b></li>
          ))}</ul>}
      {r.chart === 'bar' && <label className="check quiet"><input type="checkbox" checked={asTable} onChange={() => setAsTable(!asTable)} />{text.say('table')}</label>}
    </>
  )
}

export function ReportPage({ report }: { report: string }) {
  const { meta, text } = useApp()
  const r = meta.reports[report]!
  const data = useLoaded(() => api<ReportRows>('GET', `reports/${report}`), report)
  return (
    <>
      <div className="title"><h1>{text.label(r)}</h1><div className="bar"><button onClick={() => window.print()}>{text.say('print')}</button></div></div>
      <section className="card"><Loaded of={data}>{d => (r.chart === 'figure' ? <p className="figure"><strong><Amount report={report} value={d.rows[0]?.value ?? '0'} /></strong></p> : <Chart key={report} data={d} />)}</Loaded></section>
    </>
  )
}

export function NotesPage({ onSeen }: { onSeen: () => void }) {
  const { meta, text } = useApp()
  const notes = useLoaded(() => api<Note[]>('GET', 'notes'), 'notes')
  const work = useWork()
  return (
    <>
      <h1>{text.say('messages')}</h1>
      <Loaded of={notes}>{all => (all.length === 0 ? <p className="quiet">{text.say('no_messages')}</p> : (
        <section className="card">
          <ul className="files">{all.map(n => (
            <li key={n.id} className={n.seen ? '' : 'fresh'}>{meta.entities[n.entity] ? <Link to={`/e/${n.entity}/${n.record_id}`}>{text.language === 'ar' ? n.message_ar : n.message}</Link> : n.message} <span className="quiet">{text.time(n.at)}</span></li>
          ))}</ul>
          {all.some(n => !n.seen) && <button disabled={work.busy} onClick={() => work.run(async () => {
            await api('POST', 'notes/seen')
            await notes.again()
            onSeen()
          })}>{text.say('seen')}</button>}
        </section>
      ))}</Loaded>
    </>
  )
}
