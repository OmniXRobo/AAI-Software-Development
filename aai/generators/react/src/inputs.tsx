import { useEffect, useId, useRef, useState } from 'react'
import { api, query } from './api'
import { layoutOf } from './layout'
import { Failure, Group, Icon, Labelled, useWork } from './parts'
import { localTime, useApp, utcTime } from './text'
import type { Entity, Field, Option, Value, Values } from './types'

type Tie = { id: string; 'aria-describedby'?: string; 'aria-invalid'?: true; required?: boolean }

/** Fields that depend on the changed one, directly or through another one. Their old choice is no longer valid. */
export function dependents(e: Entity, changed: string): string[] {
  const found = [changed]
  for (const at of found) for (const [n, f] of Object.entries(e.fields)) if (at in f.filter_by && !found.includes(n)) found.push(n)
  return found.slice(1)
}

export function Input({ entity, name, value, label = '', values, error, required, now, onChange }: {
  entity: string; name: string; value: Value; label?: string; values: Values; error?: string; required?: boolean; now?: boolean; onChange: (value: Value, label?: string) => void
}) {
  const { meta, text } = useApp()
  const e = meta.entities[entity]!
  const f = e.fields[name]!
  const empty = Object.keys(f.filter_by).filter(p => values[p] === null || values[p] === undefined).map(p => (e.fields[p] ? text.label(e.fields[p]) : p))
  const help = [text.language === 'ar' ? f.help_ar : f.help, empty.length ? text.say('first_choose', { n: empty.join(', ') }) : ''].filter(Boolean).join(' ')
  const look = layoutOf(entity).fields[name]
  const about = { label: text.label(f), help, error: error && text.wrong(error, f), required: required ?? f.required, wide: f.format === 'multiline', width: look?.width, now }
  if (look && ['radio', 'buttons'].includes(look.widget)) return <Group {...about}><OneOf field={f} value={value} look={look.widget} onChange={onChange} /></Group>
  if (look && ['switch', 'checkbox'].includes(look.widget)) {
    // A tick has no third state: what was never answered shows as not ticked and is saved only when somebody touches it.
    return <Labelled {...about}>{tie => <span className={look.widget === 'switch' ? 'switch' : 'check'}><input {...tie} type="checkbox" role={look.widget === 'switch' ? 'switch' : undefined} checked={value === true} onChange={e => onChange(e.target.checked)} />
      <span aria-hidden="true">{text.say(value === true ? 'yes' : 'no')}</span></span>}</Labelled>
  }
  return (
    <Labelled {...about}>
      {tie => <><Control field={f} tie={tie} value={value} onChange={onChange} time={look?.widget === 'time'} hint={look && (text.language === 'ar' ? look.hint_ar : look.hint)}
        reference={{ path: `options/${entity}/${name}`, parents: Object.fromEntries([...Object.keys(f.filter_by), ...(f.period ?? []), ...(f.period?.length && values.id ? ['id'] : [])].map(p => [p, values[p] ?? null])), closed: empty.length > 0, label }} />
        {f.type === 'reference' && !empty.length && !!f.period?.length && meta.entities[f.to]?.calendar && <Others path={`options/${entity}/${name}/others`}
          parents={Object.fromEntries([...Object.keys(f.filter_by), ...f.period, ...(values.id ? ['id'] : [])].map(p => [p, values[p] ?? null]))} />}</>}
    </Labelled>
  )
}

interface Other { id: number; label: string; taken: { label: string; label_ar: string; title: string; from: string; to: string }[]; missing: { message: string; message_ar: string }[]; state: { label: string; label_ar: string; value: string }[] }

/** What the list above does not offer, and why. It asks only when somebody wants to know. */
function Others({ path, parents }: { path: string; parents: Values }) {
  const { text } = useApp()
  const [found, setFound] = useState<Other[] | null>(null)
  const address = path + query({ parents: JSON.stringify(parents) })
  const work = useWork()
  useEffect(() => setFound(null), [address])
  return (
    <span className="others">
      <button type="button" className="btn plain small" aria-expanded={!!found} disabled={work.busy} onClick={() => (found ? setFound(null) : void work.run(async () => setFound(await api<Other[]>('GET', address))))}>{text.say(found ? 'hide_others' : 'show_others')}</button>
      <Failure error={work.error} />
      {found && (found.length === 0 ? <span className="quiet">{text.say('others_none')}</span> : <ul className="quiet">{found.map(o => {
        const why = [...o.state.map(s => `${text.label(s)}: ${s.value}`), ...o.taken.map(u => `${[text.label(u), u.title].filter(Boolean).join(' ')}: ${text.time(u.from)} – ${text.time(u.to)}`), ...o.missing.map(m => (text.language === 'ar' ? m.message_ar : m.message))]
        return <li key={o.id} dir="auto"><b>{o.label}</b>: {why.join('; ') || text.say('others_unfit')}</li>
      })}</ul>)}
    </span>
  )
}

function OneOf({ field: f, value, look, onChange }: { field: Field; value: Value; look: string; onChange: (value: Value) => void }) {
  const { text } = useApp()
  const name = useId()
  const all: [string, Value][] = f.type === 'boolean' ? [[text.say('yes'), true], [text.say('no'), false]] : f.values.map(v => [text.label(v), v.value])
  if (!f.required) all.unshift([text.say('none'), null])
  return (
    <div className={look === 'buttons' ? 'group one-of' : 'checks'}>{all.map(([label, v]) => (
      <label key={String(v)} className={look === 'buttons' ? 'btn' : 'check'}><input type="radio" name={name} className={look === 'buttons' ? 'sr' : undefined} checked={(value ?? null) === v} onChange={() => onChange(v)} />{label}</label>
    ))}</div>
  )
}

interface Reference { path: string; parents: Values; closed: boolean; label: string }

export function Control({ field: f, tie, value, onChange, reference, hint, time }: {
  field: Field; tie: Tie; value: Value; onChange: (value: Value, label?: string) => void; reference?: Reference; hint?: string; time?: boolean
}) {
  const { text } = useApp()
  const shown = value === null || value === undefined ? '' : String(value)
  if (f.type === 'reference' && reference) return <Choose tie={tie} value={value as number | null} onChange={onChange} hint={hint} {...reference} />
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
  if (f.format === 'multiline') return <textarea {...tie} rows={4} dir="auto" maxLength={f.length || undefined} placeholder={hint || undefined} value={shown} onChange={e => onChange(e.target.value)} />
  const type = time ? 'time' : f.type === 'date' ? 'date' : { email: 'email', phone: 'tel', url: 'url' }[f.format] ?? 'text'
  const amount = f.type === 'integer' || f.type === 'decimal'
  return <input {...tie} type={type} inputMode={amount ? (f.type === 'integer' ? 'numeric' : 'decimal') : undefined} dir={f.type === 'text' ? 'auto' : undefined}
    maxLength={(f.type === 'text' && f.length) || undefined} autoComplete="off" placeholder={hint || undefined} value={shown} onChange={e => onChange(e.target.value)} />
}

/** Finds a record by typing. The list comes from the server and holds only what fits the fields it depends on. */
export function Choose({ tie, value, label, path, parents, closed, hint, load, onChange }: Reference & { tie: Tie; load?: (typed: string) => Promise<Option[]>; hint?: string; value: number | null; onChange: (value: Value, label?: string) => void }) {
  const { text } = useApp()
  const list = useId()
  const [typed, setTyped] = useState<string | null>(null) // null: the person is not searching
  const [found, setFound] = useState<Option[]>([])
  const [answer, setAnswer] = useState<'wait' | 'here' | 'failed'>('wait')
  const [at, setAt] = useState(0)
  const box = useRef<HTMLUListElement>(null)
  const address = path + query({ parents: Object.keys(parents).length ? JSON.stringify(parents) : '', q: typed ?? '' })
  const open = typed !== null
  const from = path + JSON.stringify(parents)
  useEffect(() => setFound([]), [from]) // what belonged to the former choice above is never offered again
  useEffect(() => {
    if (!open) return
    let wanted = true // an answer that comes after the next question is not shown
    setAnswer('wait')
    const wait = setTimeout(() => (load ? load(typed) : api<Option[]>('GET', address)).then(got => {
      if (!wanted) return
      setFound(got)
      setAt(0)
      setAnswer('here')
    }, () => {
      if (!wanted) return
      setFound([])
      setAnswer('failed')
    }), 150)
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
        autoComplete="off" dir="auto" disabled={closed} placeholder={hint || text.say('type_search')} value={typed ?? (value === null || value === undefined ? '' : label || `#${value}`)}
        onChange={e => (e.target.value === '' && !open ? take(null) : setTyped(e.target.value))} onClick={() => setTyped(t => t ?? '')}
        onBlur={() => {
          if (typed === '' && value !== null && !found.length && answer === 'here') take(null)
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
        {open && !found.length && <li role="option" aria-disabled="true" aria-selected={false} className="quiet">{text.say(({ wait: 'loading', here: 'nothing', failed: 'offline' } as const)[answer])}</li>}
      </ul>
    </div>
  )
}
