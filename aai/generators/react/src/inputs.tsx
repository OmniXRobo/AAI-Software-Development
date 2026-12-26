import { useEffect, useId, useRef, useState } from 'react'
import { api, query } from './api'
import { Icon, Labelled } from './parts'
import { localTime, useApp, utcTime } from './text'
import type { Entity, Field, Option, Value, Values } from './types'

type Tie = { id: string; 'aria-describedby'?: string; 'aria-invalid'?: true; required?: boolean }

/** Fields that depend on the changed one, directly or through another one. Their old choice is no longer valid. */
export function dependents(e: Entity, changed: string): string[] {
  const found = [changed]
  for (const at of found) for (const [n, f] of Object.entries(e.fields)) if (at in f.filter_by && !found.includes(n)) found.push(n)
  return found.slice(1)
}

export function Input({ entity, name, value, label = '', values, error, onChange }: {
  entity: string; name: string; value: Value; label?: string; values: Values; error?: string; onChange: (value: Value, label?: string) => void
}) {
  const { meta, text } = useApp()
  const e = meta.entities[entity]!
  const f = e.fields[name]!
  const empty = Object.keys(f.filter_by).filter(p => values[p] === null || values[p] === undefined).map(p => (e.fields[p] ? text.label(e.fields[p]) : p))
  const help = [text.language === 'ar' ? f.help_ar : f.help, empty.length ? text.say('first_choose', { n: empty.join(', ') }) : ''].filter(Boolean).join(' ')
  return (
    <Labelled label={text.label(f)} help={help} error={error && text.wrong(error, f)} required={f.required} wide={f.format === 'multiline'}>
      {tie => <Control field={f} tie={tie} value={value} onChange={onChange}
        reference={{ path: `options/${entity}/${name}`, parents: Object.fromEntries(Object.keys(f.filter_by).map(p => [p, values[p] ?? null])), closed: empty.length > 0, label }} />}
    </Labelled>
  )
}

interface Reference { path: string; parents: Values; closed: boolean; label: string }

export function Control({ field: f, tie, value, onChange, reference }: { field: Field; tie: Tie; value: Value; onChange: (value: Value, label?: string) => void; reference?: Reference }) {
  const { text } = useApp()
  const shown = value === null || value === undefined ? '' : String(value)
  if (f.type === 'reference' && reference) return <Choose tie={tie} value={value as number | null} onChange={onChange} {...reference} />
  if (f.values.length) {
    return (
      <select {...tie} value={shown} onChange={e => onChange(f.values.find(v => String(v.value) === e.target.value)?.value ?? null)}>
        <option value="">{text.say('choose')}</option>
        {f.values.map(v => <option key={String(v.value)} value={String(v.value)}>{text.label(v)}</option>)}
      </select>
    )
  }
  if (f.type === 'boolean') {
    return (
      <select {...tie} value={shown} onChange={e => onChange(e.target.value === '' ? null : e.target.value === 'true')}>
        <option value="">{text.say('choose')}</option><option value="true">{text.say('yes')}</option><option value="false">{text.say('no')}</option>
      </select>
    )
  }
  if (f.type === 'datetime') {
    return <input {...tie} type="datetime-local" value={shown && localTime(shown, text.timezone)} onChange={e => onChange(e.target.value ? utcTime(e.target.value, text.timezone) : null)} />
  }
  if (f.format === 'multiline') return <textarea {...tie} rows={4} dir="auto" maxLength={f.length || undefined} value={shown} onChange={e => onChange(e.target.value)} />
  const type = f.type === 'date' ? 'date' : { email: 'email', phone: 'tel', url: 'url' }[f.format] ?? 'text'
  const amount = f.type === 'integer' || f.type === 'decimal'
  return <input {...tie} type={type} inputMode={amount ? (f.type === 'integer' ? 'numeric' : 'decimal') : undefined} dir={f.type === 'text' ? 'auto' : undefined}
    maxLength={(f.type === 'text' && f.length) || undefined} autoComplete="off" value={shown} onChange={e => onChange(e.target.value)} />
}

/** Finds a record by typing. The list comes from the server and holds only what fits the fields it depends on. */
function Choose({ tie, value, label, path, parents, closed, onChange }: Reference & { tie: Tie; value: number | null; onChange: (value: Value, label?: string) => void }) {
  const { text } = useApp()
  const list = useId()
  const [typed, setTyped] = useState<string | null>(null) // null: the person is not searching
  const [found, setFound] = useState<Option[]>([])
  const [at, setAt] = useState(0)
  const box = useRef<HTMLUListElement>(null)
  const address = path + query({ parents: Object.keys(parents).length ? JSON.stringify(parents) : '', q: typed ?? '' })
  const open = typed !== null
  useEffect(() => {
    if (!open) return
    let wanted = true
    const wait = setTimeout(() => api<Option[]>('GET', address).then(got => {
      if (!wanted) return
      setFound(got)
      setAt(0)
    }, () => wanted && setFound([])), 150)
    return () => {
      wanted = false
      clearTimeout(wait)
    }
  }, [open, address])
  useEffect(() => box.current?.children[at]?.scrollIntoView?.({ block: 'nearest' }), [at])
  const take = (o: Option | null) => {
    onChange(o?.id ?? null, o?.label ?? '')
    setTyped(null)
  }
  return (
    <div className="choose">
      <input {...tie} role="combobox" aria-expanded={open} aria-controls={list} aria-autocomplete="list" aria-activedescendant={open && found[at] ? `${list}-${at}` : undefined}
        autoComplete="off" dir="auto" disabled={closed} placeholder={text.say('type_search')} value={typed ?? (value === null || value === undefined ? '' : label || `#${value}`)}
        onChange={e => (e.target.value === '' && !open ? take(null) : setTyped(e.target.value))} onClick={() => setTyped(t => t ?? '')}
        onBlur={() => {
          if (typed === '' && value !== null && !found.length) take(null)
          setTyped(null)
        }}
        onKeyDown={e => {
          if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault()
            if (!open) setTyped('')
            else setAt(i => Math.max(0, Math.min(found.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1))))
          } else if (e.key === 'Enter' && open) {
            e.preventDefault()
            if (found[at]) take(found[at])
          } else if (e.key === 'Escape' && open) {
            e.stopPropagation()
            e.preventDefault()
            setTyped(null)
          }
        }} />
      {value !== null && value !== undefined && !closed && !open &&
        <button type="button" className="btn plain icon small" aria-label={text.say('clear')} onClick={() => take(null)}><Icon name="close" /></button>}
      <ul id={list} role="listbox" hidden={!open} ref={box} aria-label={text.say('choose')}>
        {found.map((o, i) => (
          <li key={o.id} id={`${list}-${i}`} role="option" aria-selected={i === at} dir="auto" onPointerDown={e => {
            e.preventDefault()
            take(o)
          }}>{o.label}</li>
        ))}
        {open && !found.length && <li role="option" aria-disabled="true" aria-selected={false} className="quiet">{text.say('nothing')}</li>}
      </ul>
    </div>
  )
}
