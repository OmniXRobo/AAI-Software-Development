import { useCallback, useEffect, useRef, useState } from 'react'
import { api, query, Refusal } from './api'
import { given, shownProblems, type Given } from './compose'
import { START, writeAsk } from './grid'
import { Steps, type ManualPart } from './help'
import { Empty, Failure, Head, Icon, Labelled, Link, Loaded, useLoaded, useWork } from './parts'
import { go } from './route'
import { topicOf } from './library'
import { useApp, type Text } from './text'
import type { Condition, Meta, Row, Value } from './types'
import { useVoice } from './voice'

interface Said { code: string; message: string; message_ar: string; number: number; fields: Record<string, string>; reasons: string[] }
interface Pick { label: string; field: string; value: string }
interface Shown { entity: string; item: Row; notes: Record<string, string>; fields: string[] }
interface Reply {
  say: string; result: string; draft: object | null; picks: Pick[]; summary: Shown[]; proposal: number | null; record: Shown | null; reasons: { title: string; error: { error: Said } }[]
  links: { entity: string; id: number | null; label: string; filter: Condition[] | null }[]; model: string; model_missing: boolean; manual?: ManualPart[]; form: Record<string, Value> | null; page?: Given | null; step?: string
}
interface Done { id: number; entity: string; number: string; sent?: boolean }
type Line = { mine: string } | { reply: Reply; done?: Done }

export const assistantName = (meta: Meta, text: Text) => (text.language === 'ar' ? meta.assistant?.name_ar : meta.assistant?.name) || text.say('assistant')

/** The face of the assistant: a white falcon, or a star when the blueprint names none. */
export function Face() {
  const { meta } = useApp()
  if (meta.assistant?.avatar !== 'falcon') return <Icon name="star" />
  return <img src="/falcon.svg" alt="" width="48" height="48" draggable={false} />
}

// The conversation lives as long as the page of the browser: it goes along when somebody opens another screen.
let kept: Line[] = []
const YES = /^\s*(yes|confirm|ok|okay|save it|save|نعم|تأكيد|أؤكد|اكد|أكد|موافق|احفظ)[.!]?\s*$/i
const SEND = /^\s*(yes,? )?(confirm and submit|submit it|save and submit|نعم،? ?أرسل|تأكيد وإرسال|أكد وأرسل|احفظ وأرسل)[.!]?\s*$/i

/** What the person looks at: the page, the record on it, and the problems that it shows. The assistant reads the record again with the rights of the person. */
function here(at: URL, meta: Meta) {
  const [, first = '', name = '', id = ''] = at.pathname.split('/')
  const desk = first === 'desk' ? meta.desks?.find(d => d.key === name) : undefined
  const chosen = Number(desk ? at.searchParams.get('id') : first === 'e' ? id : '') || null
  return { page: topicOf(at.pathname, Object.keys(meta.compose ?? {})), entity: desk?.entity ?? (first === 'e' ? name : ''), id: chosen, problems: shownProblems().map(p => ({ message: p.message, message_ar: p.message_ar })) }
}

export function AssistantPage() {
  const { meta, text } = useApp()
  return (
    <>
      <Head title={assistantName(meta, text)} crumbs={[['/', text.say('home')]]} note={text.say('assistant_note')}>
        {meta.assistant!.see && <button className="btn" onClick={() => go('/assistant/actions')}><Icon name="history" />{text.say('assistant_actions')}</button>}
      </Head>
      <section className="card talk"><Talk at={new URL(location.href)} /></section>
    </>
  )
}

/** The assistant beside every page. The page stays usable, and the assistant knows which one it is. */
export function Floating({ at }: { at: URL }) {
  const { meta, text } = useApp()
  const [open, setOpen] = useState(false)
  const name = assistantName(meta, text)
  const button = useRef<HTMLButtonElement>(null)
  const close = () => {
    setOpen(false)
    button.current?.focus()
  }
  return (
    <aside className="companion" aria-label={name}>
      {open && <section className="card talk" onKeyDown={e => e.key === 'Escape' && close()}>
        <header className="row apart"><h2 className="row"><span className="face small"><Face /></span>{name}</h2><span className="row"><Link to="/assistant" className="btn plain icon small" aria-label={text.say('whole_page')}><Icon name="link" /></Link>
          <button type="button" className="btn plain icon small" aria-label={text.say('close')} onClick={close}><Icon name="close" /></button></span></header>
        <Talk at={at} />
      </section>}
      <button ref={button} type="button" className="face" aria-expanded={open} aria-label={text.say('talk_open', { n: name })} title={text.say('talk_open', { n: name })} onClick={() => setOpen(!open)}><Face /></button>
    </aside>
  )
}

/** A conversation with the assistant, written or spoken. It stays in this page of the browser; only the list of what the assistant did is kept. */
function Talk({ at }: { at: URL }) {
  const { meta, text } = useApp()
  const own = meta.assistant!
  const [lines, show] = useState<Line[]>(kept)
  const setLines = useCallback((next: Line[]) => {
    kept = next
    show(next)
  }, [])
  const [typed, setTyped] = useState('')
  const work = useWork()
  const box = useRef<HTMLInputElement>(null)
  const end = useRef<HTMLDivElement>(null)
  const draft = [...lines].reverse().flatMap(l => ('reply' in l && !l.done ? [l.reply.draft] : 'done' in l && l.done ? [null] : []))[0] ?? null
  useEffect(() => {
    const log = end.current?.parentElement
    if (log) log.scrollTop = log.scrollHeight
    end.current?.scrollIntoView?.({ block: 'nearest' })
  }, [lines])
  const ask = (mine: string, body: object) => work.run(async () => {
    const before = lines
    setLines([...before, { mine }])
    setTyped('')
    try {
      const reply = await api<Reply>('POST', 'assistant/messages', { draft, here: here(at, meta), ...body })
      voice.say(reply.say)
      setLines([...before, { mine: reply.result === 'REFUSED' && !reply.links.length ? '…' : mine }, { reply }])
    } catch (e) {
      setLines(before)
      setTyped(mine)
      throw e
    } finally {
      box.current?.focus()
    }
  })
  const confirm = (at: number, reply: Reply, send = false) => work.run(async () => {
    const done = await api<Done>('POST', 'assistant/confirm', { proposal: reply.proposal, send })
    setLines(lines.map((l, i) => (i === at && 'reply' in l ? { ...l, done } : l)))
    voice.say(text.say(done.sent ? 'assistant_sent' : 'assistant_saved', { n: done.number }))
  })
  const newest = lines.length - 1
  const write = (words: string) => {
    const said = words.trim()
    const last = lines[newest]
    if (!said) return
    setTyped('')
    // Yes counts only for the summary that is on the screen now.
    if (last && 'reply' in last && !last.done && last.reply.proposal && (YES.test(said) || (SEND.test(said) && last.reply.step))) return void confirm(newest, last.reply, SEND.test(said))
    void ask(said, { text: said })
  }
  const voice = useVoice(write)
  return (
    <>
        <div role="log" aria-label={assistantName(meta, text)}><ol>
          {lines.length === 0 && <li><p>{text.say('assistant_start')}</p>
            <div className="row">{own.examples.map(x => <button key={x.text} type="button" className="btn" onClick={() => {
              setTyped(text.language === 'ar' ? x.text_ar : x.text)
              box.current?.focus()
            }}>{text.language === 'ar' ? x.text_ar : x.text}</button>)}</div></li>}
          {lines.map((l, i) => ('mine' in l ? <li key={i} className="mine"><p dir="auto">{l.mine}</p></li>
            : <li key={i}><Answer reply={l.reply} last={i === newest && !work.busy} done={l.done} onPick={p => void ask(p.label, { field: p.field, value: p.value })} onConfirm={send => void confirm(i, l.reply, send)} /></li>))}
          {work.busy && <li><p className="quiet">{text.say('assistant_works')}</p></li>}
        </ol><div ref={end} /></div>
        <Failure error={work.error} />
        <form className="row" onSubmit={e => {
          e.preventDefault()
          write(typed)
        }}>
          <input ref={box} className="input grow" aria-label={text.say('assistant_ask')} placeholder={text.say('assistant_ask')} value={typed} maxLength={1000} autoComplete="off" dir="auto" onChange={e => setTyped(e.target.value)} />
          {own.voice && <button type="button" className={`btn icon speak${voice.listening ? ' on' : ''}`} aria-pressed={voice.listening} aria-label={text.say(voice.listening ? 'talk_stop' : 'talk_speak')} title={text.say(voice.listening ? 'talk_stop' : 'talk_speak')} disabled={work.busy} onClick={voice.toggle}><Microphone /></button>}
          <button className="btn primary" disabled={work.busy}><Icon name="send" />{text.say('send')}</button>
        </form>
        {own.voice && <div className="row apart voice"><span role="status" className="quiet">{voice.note}</span><label className="check"><input type="checkbox" checked={voice.aloud} onChange={e => voice.setAloud(e.target.checked)} />{text.say('talk_aloud')}</label></div>}
    </>
  )
}

const Microphone = () => <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3" /></svg>

function Answer({ reply: r, last, done, onPick, onConfirm }: { reply: Reply; last: boolean; done?: Done; onPick: (p: Pick) => void; onConfirm: (send: boolean) => void }) {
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
      {done && <div className="banner good" role="status"><Icon name="done" /><div>{text.say(done.sent ? 'assistant_sent' : 'assistant_saved', { n: done.number })} <Link to={`/e/${done.entity}/${done.id}`}>{text.say('open_record')}</Link></div></div>}
      {last && !done && (r.picks.length > 0 || r.proposal || form || r.page) && <div className="row">
        {r.proposal && <button className="btn primary" onClick={() => onConfirm(false)}><Icon name="check" />{text.say('confirm')}</button>}
        {r.proposal && r.step && <button className="btn" onClick={() => onConfirm(true)}><Icon name="send" />{text.say('confirm_send')}</button>}
        {r.picks.map((p, i) => <button key={i} className="btn" onClick={() => onPick(p)}><span dir="auto">{p.label}</span></button>)}
        {form && <Link className="btn" to={`${form}&watch=1`}><Icon name="edit" />{text.say('guide')}</Link>}
        {r.page && <button type="button" className="btn plain" onClick={() => {
          given.now = r.page!
          go(`/e/${own.entity}/new?filled=${Date.now()}`)
        }}>{text.say('open_form')}</button>}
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
        <Labelled label={text.say('result')}>{tie => <select {...tie} name="result"><option value="">{text.say('all_results')}</option>{['PROPOSED', 'CONFIRMED', 'REFUSED', 'ANSWERED', 'ASKED', 'SUBMITTED', 'UNAVAILABLE', 'FILLED', 'STOPPED'].map(r => <option key={r} value={r}>{text.maybe(`result_${r}`)}</option>)}</select>}</Labelled>
        <Labelled label={text.say('from')}>{tie => <input {...tie} type="date" name="from" />}</Labelled>
        <Labelled label={text.say('until_day')}>{tie => <input {...tie} type="date" name="until" />}</Labelled>
        <button className="btn"><Icon name="filter" />{text.say('filter')}</button>
      </form>
      <Loaded of={list}>{l => (l.items.length === 0 ? <section className="card"><Empty icon="done">{text.say('nothing')}</Empty></section> : (
        <section className="card flush">
          <div className="scroll" tabIndex={0} role="region" aria-label={title}><table className="cards">
            <thead><tr>{(['time', 'username', 'request', 'result', 'record', 'model'] as const).map(w => <th key={w} scope="col">{text.say(w)}</th>)}</tr></thead>
            <tbody>{l.items.map(a => <tr key={a.id}><td data-label={text.say('time')}>{text.time(a.at)}</td><td data-label={text.say('username')}>{a.username}</td><td data-label={text.say('request')} dir="auto" title={a.request}>{a.request}</td>
              <td data-label={text.say('result')}><span className={`chip ${{ CONFIRMED: 'good', SUBMITTED: 'good', REFUSED: 'bad', UNAVAILABLE: 'warn' }[a.result] ?? 'info'}`}>{text.maybe(`result_${a.result}`)}</span></td>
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
