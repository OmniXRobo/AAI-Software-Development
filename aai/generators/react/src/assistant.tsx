import { useEffect, useRef, useState } from 'react'
import { api, query, Refusal } from './api'
import { START, writeAsk } from './grid'
import { Steps, type ManualPart } from './help'
import { Empty, Failure, Head, Icon, Labelled, Link, Loaded, useLoaded, useWork } from './parts'
import { go } from './route'
import { useApp } from './text'
import type { Condition, Row, Value } from './types'

interface Said { code: string; message: string; message_ar: string; number: number; fields: Record<string, string>; reasons: string[] }
interface Pick { label: string; field: string; value: string }
interface Shown { entity: string; item: Row; notes: Record<string, string>; fields: string[] }
interface Reply {
  say: string; result: string; draft: object | null; picks: Pick[]; summary: Shown[]; proposal: number | null; record: Shown | null; reasons: { title: string; error: { error: Said } }[]
  links: { entity: string; id: number | null; label: string; filter: Condition[] | null }[]; model: string; model_missing: boolean; manual?: ManualPart[]; form: Record<string, Value> | null
}
type Line = { mine: string } | { reply: Reply; done?: { id: number; entity: string; number: string } }

/** A conversation with the assistant. It is only on this page: whoever leaves it leaves nothing behind but the list of what the assistant did. */
export function AssistantPage() {
  const { meta, text } = useApp()
  const own = meta.assistant!
  const [lines, setLines] = useState<Line[]>([])
  const [typed, setTyped] = useState('')
  const work = useWork()
  const box = useRef<HTMLInputElement>(null)
  const end = useRef<HTMLDivElement>(null)
  const draft = [...lines].reverse().flatMap(l => ('reply' in l && !l.done ? [l.reply.draft] : 'done' in l && l.done ? [null] : []))[0] ?? null
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'nearest' })
  }, [lines])
  const ask = (mine: string, body: object) => work.run(async () => {
    const before = lines
    setLines([...before, { mine }])
    setTyped('')
    try {
      const reply = await api<Reply>('POST', 'assistant/messages', { draft, ...body })
      setLines([...before, { mine: reply.result === 'REFUSED' && !reply.links.length ? '…' : mine }, { reply }])
    } catch (e) {
      setLines(before)
      setTyped(mine)
      throw e
    } finally {
      box.current?.focus()
    }
  })
  const confirm = (at: number, reply: Reply) => work.run(async () => {
    const done = await api<{ id: number; entity: string; number: string }>('POST', 'assistant/confirm', { proposal: reply.proposal })
    setLines(lines.map((l, i) => (i === at && 'reply' in l ? { ...l, done } : l)))
  })
  const newest = lines.length - 1
  return (
    <>
      <Head title={text.say('assistant')} crumbs={[['/', text.say('home')]]} note={text.say('assistant_note')}>
        {own.see && <button className="btn" onClick={() => go('/assistant/actions')}><Icon name="history" />{text.say('assistant_actions')}</button>}
      </Head>
      <section className="card talk">
        <div role="log" aria-label={text.say('assistant')}><ol>
          {lines.length === 0 && <li><p>{text.say('assistant_start')}</p>
            <div className="row">{own.examples.map(x => <button key={x.text} type="button" className="btn" onClick={() => {
              setTyped(text.language === 'ar' ? x.text_ar : x.text)
              box.current?.focus()
            }}>{text.language === 'ar' ? x.text_ar : x.text}</button>)}</div></li>}
          {lines.map((l, i) => ('mine' in l ? <li key={i} className="mine"><p dir="auto">{l.mine}</p></li>
            : <li key={i}><Answer reply={l.reply} last={i === newest && !work.busy} done={l.done} onPick={p => void ask(p.label, { field: p.field, value: p.value })} onConfirm={() => void confirm(i, l.reply)} /></li>))}
          {work.busy && <li><p className="quiet">{text.say('assistant_works')}</p></li>}
        </ol></div>
        <div ref={end} />
        <Failure error={work.error} />
        <form className="row" onSubmit={e => {
          e.preventDefault()
          if (typed.trim()) void ask(typed.trim(), { text: typed.trim() })
        }}>
          <input ref={box} className="input grow" aria-label={text.say('assistant_ask')} placeholder={text.say('assistant_ask')} value={typed} maxLength={1000} autoComplete="off" dir="auto" onChange={e => setTyped(e.target.value)} />
          <button className="btn primary" disabled={work.busy}><Icon name="send" />{text.say('send')}</button>
        </form>
      </section>
    </>
  )
}

function Answer({ reply: r, last, done, onPick, onConfirm }: { reply: Reply; last: boolean; done?: { id: number; entity: string; number: string }; onPick: (p: Pick) => void; onConfirm: () => void }) {
  const { meta, text } = useApp()
  const own = meta.assistant!
  const why = (x: Said) => {
    const fields = Object.entries(x.fields).map(([n, c]) => `${meta.entities[own.entity]?.fields[n] ? text.label(meta.entities[own.entity]!.fields[n]!) : text.maybe(n)}: ${text.wrong(c)}`)
    const said = text.refusal(new Refusal(0, x.code, x.message, x.fields, x.reasons, x.message_ar))
    return x.code === 'validation' && !x.reasons.length && fields.length ? fields.join(', ') : said
  }
  const form = r.form && meta.entities[own.entity]?.can.create && !done
    ? `/e/${own.entity}/new${query({ ...Object.fromEntries(Object.entries(r.form).map(([n, v]) => [n, String(v)])), filled: '1' })}` : ''
  return (
    <div className="stack">
      {r.model_missing && <div className="banner warn"><Icon name="warn" /><div>{text.say('assistant_missing')} {form && <Link to={form}>{text.say('open_form')}</Link>}</div></div>}
      <p dir="auto">{r.say}</p>
      {r.reasons.length > 0 && <ul>{r.reasons.map((x, i) => <li key={i}>{x.title && <><b dir="auto">{x.title}</b>: </>}<span dir="auto">{why(x.error.error)}</span></li>)}</ul>}
      {r.manual?.map(p => <div key={p.key}><h2><Link to={`/help/${p.key}`}>{text.language === 'ar' ? p.title_ar : p.title}</Link></h2><Steps part={p} /></div>)}
      {r.summary.map((s, i) => <Facts key={i} shown={s} />)}
      {r.record && <Facts shown={r.record} />}
      {r.links.length > 0 && <ul className="row">{r.links.map((l, i) => <li key={i}><Link className="btn" to={l.id ? `/e/${l.entity}/${l.id}` : `/e/${l.entity}${query({ table: writeAsk({ ...START, filter: l.filter ?? [] }) })}`}>{l.id ? l.label : text.say('open_list', { n: l.label })}</Link></li>)}</ul>}
      {done && <div className="banner good" role="status"><Icon name="done" /><div>{text.say('assistant_saved', { n: done.number })} <Link to={`/e/${done.entity}/${done.id}`}>{text.say('open_record')}</Link></div></div>}
      {last && !done && (r.picks.length > 0 || r.proposal || form) && <div className="row">
        {r.proposal && <button className="btn primary" onClick={onConfirm}><Icon name="check" />{text.say('confirm')}</button>}
        {r.picks.map((p, i) => <button key={i} className="btn" onClick={() => onPick(p)}><span dir="auto">{p.label}</span></button>)}
        {form && <Link className="btn" to={`${form}&watch=1`}><Icon name="edit" />{text.say('guide')}</Link>}
        {form && !r.model_missing && <Link className="btn plain" to={form}>{text.say('open_form')}</Link>}
      </div>}
    </div>
  )
}

/** The values of a record or of a proposal. What nobody said is marked. */
function Facts({ shown: s }: { shown: Shown }) {
  const { meta, text } = useApp()
  const e = meta.entities[s.entity]
  if (!e) return null
  const values = s.fields.filter(n => e.fields[n] && s.item.values[n] !== null && s.item.values[n] !== undefined && s.item.values[n] !== '')
  return (
    <div className="proposal"><h2>{text.label(e)}</h2>
      <dl className="facts">{values.map(n => <div key={n}><dt>{text.label(e.fields[n]!)}</dt>
        <dd><span dir="auto">{text.show(e.fields[n]!, s.item.values[n]!, s.item.labels[n])}</span>{s.notes[n] && <> <span className="chip warn">{text.maybe(`assistant_${s.notes[n]}`)}</span></>}</dd></div>)}</dl>
    </div>
  )
}

interface Action { id: number; at: string; username: string; model: string; request: string; action: string; result: string; entity: string; record_id: number | null; title: string }

/** Every action of the assistant, for whoever checks it. */
export function ActionsPage() {
  const { meta, text } = useApp()
  const [ask, setAsk] = useState({ username: '', result: '', from: '', until: '', page: 1 })
  const list = useLoaded(() => api<{ items: Action[]; total: number }>('GET', `assistant/actions${query({ ...ask, page: String(ask.page) })}`), JSON.stringify(ask))
  const title = text.say('assistant_actions')
  return (
    <>
      <Head title={title} crumbs={[['/', text.say('home')], ['', text.say('administration')]]} />
      <form className="card row" onSubmit={e => {
        e.preventDefault()
        const data = new FormData(e.currentTarget)
        const said = (n: string) => String(data.get(n) ?? '').trim()
        setAsk({ username: said('username').toLowerCase(), result: said('result'), from: said('from'), until: said('until'), page: 1 })
      }}>
        <Labelled label={text.say('username')}>{tie => <input {...tie} name="username" autoComplete="off" />}</Labelled>
        <Labelled label={text.say('result')}>{tie => <select {...tie} name="result"><option value="">{text.say('all_results')}</option>{['PROPOSED', 'CONFIRMED', 'REFUSED', 'ANSWERED', 'ASKED', 'UNAVAILABLE', 'FILLED', 'STOPPED'].map(r => <option key={r} value={r}>{text.maybe(`result_${r}`)}</option>)}</select>}</Labelled>
        <Labelled label={text.say('from')}>{tie => <input {...tie} type="date" name="from" />}</Labelled>
        <Labelled label={text.say('until_day')}>{tie => <input {...tie} type="date" name="until" />}</Labelled>
        <button className="btn"><Icon name="filter" />{text.say('filter')}</button>
      </form>
      <Loaded of={list}>{l => (l.items.length === 0 ? <section className="card"><Empty icon="done">{text.say('nothing')}</Empty></section> : (
        <section className="card flush">
          <div className="scroll" tabIndex={0} role="region" aria-label={title}><table className="cards">
            <thead><tr>{(['time', 'username', 'request', 'result', 'record', 'model'] as const).map(w => <th key={w} scope="col">{text.say(w)}</th>)}</tr></thead>
            <tbody>{l.items.map(a => <tr key={a.id}><td data-label={text.say('time')}>{text.time(a.at)}</td><td data-label={text.say('username')}>{a.username}</td><td data-label={text.say('request')} dir="auto" title={a.request}>{a.request}</td>
              <td data-label={text.say('result')}><span className={`chip ${{ CONFIRMED: 'good', REFUSED: 'bad', UNAVAILABLE: 'warn' }[a.result] ?? 'info'}`}>{text.maybe(`result_${a.result}`)}</span></td>
              <td data-label={text.say('record')}>{a.record_id && meta.entities[a.entity] ? <Link to={`/e/${a.entity}/${a.record_id}`}>{a.title || `#${a.record_id}`}</Link> : <span dir="auto">{a.title || '–'}</span>}</td>
              <td data-label={text.say('model')} dir="ltr">{a.model || '–'}</td></tr>)}</tbody>
          </table></div>
          <nav className="pager" aria-label={title}><span role="status">{text.say('total', { n: text.amount(l.total) })}</span>
            <span className="row"><button className="btn small" disabled={ask.page === 1} onClick={() => setAsk({ ...ask, page: ask.page - 1 })}><Icon name="back" turn />{text.say('previous')}</button>
              <button className="btn small" disabled={ask.page * 25 >= l.total} onClick={() => setAsk({ ...ask, page: ask.page + 1 })}>{text.say('next')}<Icon name="next" turn /></button></span></nav>
        </section>
      ))}</Loaded>
    </>
  )
}
