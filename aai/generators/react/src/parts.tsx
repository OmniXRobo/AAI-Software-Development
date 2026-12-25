import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { Refusal } from './api'
import { go } from './route'
import { useApp } from './text'

/** Loads something and shows the wait and the failure in one way everywhere. */
export function useLoaded<T>(load: () => Promise<T>, key: string): { data: T | null; error: Refusal | null; again: () => Promise<void>; set: (data: T) => void } {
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
  useEffect(() => void again(), [key, again])
  return { data: state.data, error: state.error, again, set: data => set({ key, data, error: null }) }
}

export function Loaded<T>({ of, children }: { of: { data: T | null; error: Refusal | null; again: () => void }; children: (data: T) => ReactNode }) {
  const { text } = useApp()
  if (of.error) {
    return <div role="alert" className="box bad"><p>{text.refusal(of.error)}</p><button onClick={of.again}>{text.say('again')}</button></div>
  }
  return of.data === null ? <p className="quiet" role="status">{text.say('loading')}</p> : <>{children(of.data)}</>
}

export function Link({ to, children, ...more }: { to: string; children: ReactNode; className?: string; 'aria-current'?: 'page'; 'aria-label'?: string }) {
  return <a href={to} {...more} onClick={e => {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return
    e.preventDefault()
    go(to)
  }}>{children}</a>
}

/** A window over the page. The browser keeps the focus inside and closes it with Escape. */
export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const box = useRef<HTMLDialogElement>(null)
  const id = useId()
  const { text } = useApp()
  useEffect(() => {
    const d = box.current
    d?.showModal()
    return () => d?.close()
  }, [])
  return (
    <dialog ref={box} aria-labelledby={id} onCancel={e => {
      e.preventDefault()
      onClose()
    }}>
      <header><h2 id={id}>{title}</h2><button className="plain" onClick={onClose} aria-label={text.say('close')}>✕</button></header>
      {children}
    </dialog>
  )
}

/** A button that opens a small panel below itself. */
export function Menu({ label, children }: { label: ReactNode; children: ReactNode }) {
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
      <summary className="button">{label}</summary><div className="panel">{children}</div>
    </details>
  )
}

/** One label with its input, the help below it and what is wrong with it. */
export function Labelled({ label, help, error, required, wide, children }: {
  label: string; help?: string; error?: string; required?: boolean; wide?: boolean; children: (tie: { id: string; 'aria-describedby'?: string; 'aria-invalid'?: true; required?: boolean }) => ReactNode
}) {
  const id = useId()
  const about = [help && `${id}h`, error && `${id}e`].filter(Boolean).join(' ')
  return (
    <div className={`field${wide ? ' wide' : ''}`}>
      <label htmlFor={id} className={required ? 'must' : undefined}>{label}</label>
      {children({ id, 'aria-describedby': about || undefined, 'aria-invalid': error ? true : undefined, required })}
      {help && <small id={`${id}h`}>{help}</small>}
      {error && <small id={`${id}e`} className="wrong">{error}</small>}
    </div>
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
  return error && <div role="alert" tabIndex={-1} ref={box} className="box bad">{text.refusal(error)}</div>
}

export function State({ entity, state }: { entity: string; state: string }) {
  const { meta, text } = useApp()
  const s = meta.entities[entity]?.workflow?.states[state]
  return state ? <span className={`state${s?.final ? ' final' : ''}`}>{s ? text.label(s) : state}</span> : null
}
