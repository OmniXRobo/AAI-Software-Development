import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Refusal } from './api'
import { go } from './route'
import { useApp } from './text'
import { tone } from './look'

/** A drawing of the kit in the colour of the text around it. It never stands for words that are not there as well. */
export function Icon({ name, turn }: { name: string; turn?: boolean }) {
  return <i className={`i i-${name}${turn ? ' turn' : ''}`} aria-hidden="true" />
}

/** The shape of what is still being loaded. */
export function Bones() {
  return <>{['40%', '100%', '85%', '92%'].map(w => <span key={w} className="bone" style={{ inlineSize: w }} />)}</>
}

/** The top of every page: where the person is, its name and what can be done here. */
export function Head({ title, crumbs = [], beside, note, children }: { title: ReactNode; crumbs?: [string, string][]; beside?: ReactNode; note?: ReactNode; children?: ReactNode }) {
  const { text } = useApp()
  return (
    <header className="head">
      <div>
        {crumbs.length > 0 && <nav aria-label={text.say('path')}><ol className="crumbs">{crumbs.map(([to, name]) => <li key={to + name}>{to ? <Link to={to}>{name}</Link> : name}</li>)}</ol></nav>}
        <div className="row"><h1 dir="auto">{title}</h1>{beside}</div>
        {note && <p>{note}</p>}
      </div>
      {children && <div className="row">{children}</div>}
    </header>
  )
}

export function Empty({ icon, children, action }: { icon: string; children: ReactNode; action?: ReactNode }) {
  return <div className="empty"><Icon name={icon} /><p>{children}</p>{action}</div>
}

/** Loads something and shows the wait and the failure in one way everywhere. */
export function useLoaded<T>(load: () => Promise<T>, key: string): { data: T | null; error: Refusal | null; again: () => Promise<void>; set: (data: T) => void } {
  const { text: { language } } = useApp() // names of records come in the chosen language
  const [state, set] = useState<{ key: string; data: T | null; error: Refusal | null }>({ key: '', data: null, error: null })
  const latest = useRef({ load, key })
  latest.current = { load, key }
  const again = useCallback(async () => {
    const asked = latest.current.key
    let next: { key: string; data: T | null; error: Refusal | null }
    try {
      next = { key: asked, data: await latest.current.load(), error: null }
    } catch (e) {
      if (!(e instanceof Refusal)) throw e
      next = { key: asked, data: null, error: e }
    }
    if (latest.current.key === asked) set(next)
  }, [])
  useEffect(() => void again(), [key, again, language])
  return { data: state.data, error: state.error, again, set: data => set({ key, data, error: null }) }
}

export function Loaded<T>({ of, children }: { of: { data: T | null; error: Refusal | null; again: () => void }; children: (data: T) => ReactNode }) {
  const { text } = useApp()
  if (of.error) {
    return <div role="alert" className="banner bad"><Icon name="error" /><div>{text.refusal(of.error)}</div><button className="btn small" onClick={of.again}>{text.say('again')}</button></div>
  }
  return of.data === null ? <div className="card stack" role="status"><span className="sr">{text.say('loading')}</span><Bones /></div> : <>{children(of.data)}</>
}

export function Link({ to, children, blank, ...more }: { to: string; children: ReactNode; blank?: boolean; className?: string; 'aria-current'?: 'page'; 'aria-label'?: string }) {
  return <a href={to} {...more} {...(blank ? { target: '_blank', rel: 'noreferrer' } : {})} onClick={e => {
    if (blank || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return
    e.preventDefault()
    go(to)
  }}>{children}</a>
}

/** A window over the page. The browser keeps the focus inside and closes it with Escape. */
export function Dialog({ title, wide, onClose, children }: { title: string; wide?: boolean; onClose: () => void; children: ReactNode }) {
  const box = useRef<HTMLDialogElement>(null)
  const id = useId()
  const { text } = useApp()
  useEffect(() => {
    const d = box.current
    d?.showModal()
    return () => d?.close()
  }, [])
  return (
    <dialog ref={box} className={wide ? 'wide' : undefined} aria-labelledby={id} onCancel={e => {
      e.preventDefault()
      onClose()
    }}>
      <header><h2 id={id}>{title}</h2><button className="btn plain icon small" onClick={onClose} aria-label={text.say('close')}><Icon name="close" /></button></header>
      {children}
    </dialog>
  )
}

/** A button that opens a small panel below itself. */
export function Menu({ label, name, look = 'btn', wide = true, children }: { label: ReactNode; name?: string; look?: string; wide?: boolean; children: ReactNode }) {
  const box = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    const outside = (e: Event) => {
      const d = box.current
      if (d?.open && !(e.target instanceof Node && d.contains(e.target))) d.open = false
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [])
  return (
    <details className="menu" ref={box} onKeyDown={e => {
      if (e.key !== 'Escape' || !box.current?.open) return
      box.current.open = false
      box.current.querySelector('summary')?.focus()
    }}>
      <summary className={look} aria-label={name}>{label}</summary><div className={`panel${wide ? ' wide' : ''}`} onClick={e => {
        // A choice closes the menu; a form in it stays open.
        if (!wide && box.current && e.target instanceof Element && e.target.closest('.item, #menu a')) box.current.open = false
      }}>{children}</div>
    </details>
  )
}

interface About { help?: string; error?: string; required?: boolean; wide?: boolean; width?: number; now?: boolean }
const place = ({ wide, width = 1, required, now }: About) => `field${now ? ' now' : ''}${wide ? ' wide' : ''}${width > 1 ? ` w${width}` : ''}${required ? ' must' : ''}`

/** Several controls that answer one question together. */
export function Group({ label, help, error, children, ...more }: About & { label: string; children: ReactNode }) {
  const id = useId()
  return (
    <div className={place(more)} role="radiogroup" aria-labelledby={`${id}l`} aria-describedby={[help && `${id}h`, error && `${id}e`].filter(Boolean).join(' ') || undefined} aria-invalid={error ? true : undefined} aria-required={more.required}>
      <span className="label" id={`${id}l`}>{label}</span>
      {children}
      {help && <small id={`${id}h`}>{help}</small>}
      {error && <small id={`${id}e`} className="wrong"><Icon name="warn" />{error}</small>}
    </div>
  )
}

/** One label with its input, the help below it and what is wrong with it. */
export function Labelled({ label, help, error, required, wide, width, now, children }: About & {
  label: string; children: (tie: { id: string; 'aria-describedby'?: string; 'aria-invalid'?: true; required?: boolean }) => ReactNode
}) {
  const id = useId()
  const about = [help && `${id}h`, error && `${id}e`].filter(Boolean).join(' ')
  return (
    <div className={place({ wide, width, required, now })}>
      <label htmlFor={id}>{label}</label>
      {children({ id, 'aria-describedby': about || undefined, 'aria-invalid': error ? true : undefined, required })}
      {help && <small id={`${id}h`}>{help}</small>}
      {error && <small id={`${id}e`} className="wrong"><Icon name="warn" />{error}</small>}
    </div>
  )
}

/** The heads of pages that lie behind each other. The arrow keys follow the direction of writing. */
export function Tabs({ tabs, now, name, onPick }: { tabs: { key: string; label: string; wrong?: boolean }[]; now: string; name: string; onPick: (key: string) => void }) {
  const { text } = useApp()
  return (
    <div role="tablist" className="tabs">{tabs.map(({ key, label, wrong }) => (
      <button key={key} type="button" role="tab" id={`${name}-${key}`} aria-selected={key === now} aria-controls={`${name}-panel`} tabIndex={key === now ? 0 : -1} onClick={() => onPick(key)}
        onKeyDown={e => {
          const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key]
          if (!step) return
          const next = tabs[(tabs.findIndex(t => t.key === key) + (text.language === 'ar' ? -step : step) + tabs.length) % tabs.length]!
          onPick(next.key)
          document.getElementById(`${name}-${next.key}`)?.focus()
        }}>{label}{wrong && <> <Icon name="warn" /><span className="sr">{text.say('errors')}</span></>}</button>
    ))}</div>
  )
}

/** Runs a change: one at a time, and its failure is kept for the page. */
export function useWork() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<Refusal | null>(null)
  const running = useRef(false)
  const run = async (job: () => Promise<void>) => {
    if (running.current) return
    running.current = true
    setBusy(true)
    setError(null)
    try {
      await job()
    } catch (e) {
      if (!(e instanceof Refusal)) throw e
      setError(e)
    } finally {
      running.current = false
      setBusy(false)
    }
  }
  return { busy, error, run, forget: () => setError(null) }
}

export function Failure({ error }: { error: Refusal | null }) {
  const { text } = useApp()
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => box.current?.focus(), [error])
  return error && <div role="alert" tabIndex={-1} ref={box} className="banner bad"><Icon name="error" /><div>{text.refusal(error)}<Collisions error={error} /></div></div>
}

/** The records that stand in the way, to look at in another tab. */
function Collisions({ error }: { error: Refusal }) {
  const all = error.problems.flatMap(p => p.records)
  return all.length > 0 && <p>{all.map(r => <Link key={`${r.entity}${r.id}`} blank to={`/e/${r.entity}/${r.id}`} className="nowrap"><Icon name="link" /><span dir="auto">{r.title}</span> </Link>)}</p>
}

export function State({ entity, state }: { entity: string; state: string }) {
  const { meta, text } = useApp()
  const s = meta.entities[entity]?.workflow?.states[state]
  return state ? <span className={`chip ${tone(state, s?.final)}`}>{s ? text.label(s) : state}</span> : null
}
