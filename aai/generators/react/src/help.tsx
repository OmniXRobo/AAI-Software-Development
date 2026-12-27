import { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { Failure, Head, Icon, Link, Loaded, useLoaded, useWork } from './parts'
import { useApp } from './text'

export interface ManualPart { key: string; title: string; title_ar: string; steps: string[]; steps_ar: string[]; own?: boolean }

/** The steps of one part, in the language of the page. */
export function Steps({ part: p }: { part: ManualPart }) {
  const { text } = useApp()
  return <ol className="steps-list">{(text.language === 'ar' ? p.steps_ar : p.steps).map((s, i) => <li key={i}>{s}</li>)}</ol>
}

/** The manual, and a question that only the manual answers. */
export function HelpPage({ part }: { part: string }) {
  const { text } = useApp()
  const all = useLoaded(() => api<{ parts: ManualPart[] }>('GET', 'help'), 'help')
  const [typed, setTyped] = useState('')
  const [answer, setAnswer] = useState<{ found: boolean; parts: ManualPart[] } | null>(null)
  const work = useWork()
  const named = (p: ManualPart) => (text.language === 'ar' ? p.title_ar : p.title)
  return (
    <>
      <Head title={text.say('help')} crumbs={[['/', text.say('home')]]} />
      <section className="card stack">
        <form className="row ask" onSubmit={e => {
          e.preventDefault()
          if (typed.trim()) void work.run(async () => setAnswer(await api('POST', 'help/questions', { text: typed.trim() })))
        }}>
          <input className="input grow" aria-label={text.say('help_ask')} placeholder={text.say('help_ask')} value={typed} maxLength={500} dir="auto" autoComplete="off" onChange={e => setTyped(e.target.value)} />
          <button className="btn primary" disabled={work.busy}><Icon name="search" />{text.say('ask')}</button>
        </form>
        <Failure error={work.error} />
        <div role="status" className="stack">{answer && (answer.found ? answer.parts.map(p => <div key={p.key}><h2><Link to={`/help/${p.key}`}>{named(p)}</Link></h2><Steps part={p} /></div>) : <p>{text.say('help_none')}</p>)}</div>
      </section>
      <Loaded of={all}>{a => <>{[true, false].map(own => {
        const parts = a.parts.filter(p => p.own === own)
        return parts.length > 0 && <section key={String(own)} className="card stack"><h2>{text.say(own ? 'help_own' : 'help_others')}</h2>{parts.map(p => <PartOf key={p.key} part={p} open={p.key === part} />)}</section>
      })}</>}</Loaded>
    </>
  )
}

function PartOf({ part: p, open }: { part: ManualPart; open: boolean }) {
  const { text } = useApp()
  const box = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    if (open) box.current?.scrollIntoView?.({ block: 'center' })
  }, [open])
  return <details ref={box} id={p.key} open={open}><summary>{text.language === 'ar' ? p.title_ar : p.title}</summary><Steps part={p} /></details>
}
