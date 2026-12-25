import { useId, useState } from 'react'
import { api, asked, query } from './api'
import { cells } from './custom'
import { Control } from './inputs'
import { Dialog, Failure, Labelled, Link, Loaded, Menu, State, useLoaded, useWork } from './parts'
import { go } from './route'
import { useApp, type Word } from './text'
import type { Ask, Condition, Entity, Field, Page, Row, Value } from './types'

export const START: Ask = { filter: [], q: '', sort: '', dir: '', page: 1, size: 25, columns: [] }

/** The table as the address keeps it. Anything wrong in the address counts as not given. */
export function readAsk(text: string | null): Ask {
  try {
    const got = JSON.parse(text ?? '{}') as Partial<Ask>
    return { ...START, ...got, filter: Array.isArray(got.filter) ? got.filter : [], columns: Array.isArray(got.columns) ? got.columns : [] }
  } catch {
    return START
  }
}

export const writeAsk = (ask: Ask): string => {
  const kept = Object.fromEntries(Object.entries(ask).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(START[k as keyof Ask])))
  return Object.keys(kept).length ? JSON.stringify(kept) : ''
}

export const recordTitle = (e: Entity, r: Row, text: { show: (f: Field, v: Value, n?: string) => string }) =>
  [r.number, ...e.title.map(n => text.show(e.fields[n]!, r.values[n] ?? null, r.labels[n]))].filter(Boolean).join(' · ') || `#${r.id}`

export function Cell({ entity, name, row }: { entity: string; name: string; row: Row }) {
  const { meta, text } = useApp()
  const f = meta.entities[entity]!.fields[name]!
  const value = row.values[name] ?? null
  const own = cells[`${entity}.${name}`]
  if (own) return <>{own(value, row)}</>
  return <span dir="auto">{text.show(f, value, row.labels[name])}</span>
}

/** The table of one entity. The server pages, sorts, filters and searches. `fixed` limits it to the lines of one record. */
export function Grid({ entity, ask, onAsk, fixed }: { entity: string; ask: Ask; onAsk: (ask: Ask) => void; fixed?: { field: string; id: number; open: boolean } }) {
  const { meta, text } = useApp()
  const e = meta.entities[entity]!
  const [importing, setImporting] = useState(false)
  const full = { ...ask, filter: fixed ? [...ask.filter, { field: fixed.field, op: '=', value: fixed.id }] : ask.filter }
  const list = useLoaded(() => api<Page>('GET', `records/${entity}${asked(full)}`), entity + asked(full))
  const known = ask.columns.filter(c => c in e.fields)
  const columns = (known.length ? known : e.screen.columns).filter(c => c !== fixed?.field)
  const change = (part: Partial<Ask>) => onAsk({ ...ask, page: 1, ...part })
  const head = [...(e.number ? [['sys_number', text.say('number')]] : []), ...columns.map(c => [c, text.label(e.fields[c]!)]), ...(e.workflow ? [['sys_state', text.say('state')]] : [])] as [string, string][]
  const sorted = ask.sort || e.screen.sort
  const falling = ask.dir ? ask.dir === 'desc' : e.screen.descending
  const amount = (c: string) => ['integer', 'decimal'].includes(e.fields[c]?.type ?? '') && !e.fields[c]?.values.length
  const fresh = `/e/${entity}/new${fixed ? query({ [fixed.field]: String(fixed.id) }) : ''}`
  return (
    <section aria-label={text.plural(e)}>
      <div className="bar">
        <Search value={ask.q} onChange={q => change({ q })} />
        <Filters entity={entity} ask={ask} onChange={filter => change({ filter })} />
        <Menu label={text.say('columns')}>
          <fieldset><legend>{text.say('columns')}</legend>
            {Object.entries(e.fields).map(([n, f]) => (
              <label key={n} className="check"><input type="checkbox" checked={columns.includes(n)} disabled={columns.length === 1 && columns.includes(n)}
                onChange={() => onAsk({ ...ask, columns: Object.keys(e.fields).filter(c => (c === n ? !columns.includes(c) : columns.includes(c))) })} />{text.label(f)}</label>
            ))}
          </fieldset>
        </Menu>
        {!fixed && <Views entity={entity} ask={ask} onAsk={onAsk} />}
        <a className="button" href={`/api/records/${entity}/export${asked({ ...full, page: 0, size: 0 })}`} download>{text.say('export')}</a>
        {e.can.create && !fixed && <button onClick={() => setImporting(true)}>{text.say('import')}</button>}
        {e.can.create && (fixed?.open ?? true) && <Link className="button main" to={fresh}>{text.say('add')}</Link>}
      </div>
      <Loaded of={list}>{page => (
        <>
          <div className="scroll" tabIndex={0} role="region" aria-label={text.plural(e)}>
            <table>
              <thead><tr>{head.map(([c, label]) => (
                <th key={c} scope="col" className={amount(c) ? 'amount' : ''} aria-sort={sorted === c ? (falling ? 'descending' : 'ascending') : undefined}>
                  <button className="plain" onClick={() => change({ sort: c, dir: sorted === c && !falling ? 'desc' : 'asc' })}>
                    {label}<span aria-hidden="true">{sorted === c ? (falling ? ' ↓' : ' ↑') : ''}</span>
                  </button>
                </th>
              ))}<th scope="col">{text.say('changed')}</th></tr></thead>
              <tbody>{page.items.map(r => (
                <tr key={r.id}>{head.map(([c], i) => {
                  const content = c === 'sys_number' ? r.number : c === 'sys_state' ? <State entity={entity} state={r.state} /> : <Cell entity={entity} name={c} row={r} />
                  return <td key={c} className={amount(c) ? 'amount' : ''}>{i ? content : <Link to={`/e/${entity}/${r.id}`}>{c !== 'sys_number' && r.values[c] === null ? `#${r.id}` : content}</Link>}</td>
                })}<td className="quiet">{text.time(r.updated_at)}</td></tr>
              ))}</tbody>
            </table>
          </div>
          {!page.items.length && <p className="quiet empty">{text.say(ask.q || ask.filter.length ? 'nothing_found' : 'nothing')}</p>}
          <Pages page={page} onChange={(n, size) => onAsk({ ...ask, page: n, size })} />
        </>
      )}</Loaded>
      {importing && <Import entity={entity} onClose={done => {
        setImporting(false)
        if (done) void list.again()
      }} />}
    </section>
  )
}

function Search({ value, onChange }: { value: string; onChange: (q: string) => void }) {
  const { text } = useApp()
  return (
    <form role="search" key={value} onSubmit={e => {
      e.preventDefault()
      onChange(String(new FormData(e.currentTarget).get('q') ?? '').trim())
    }}>
      <input name="q" type="search" dir="auto" aria-label={text.say('search')} placeholder={text.say('search')} defaultValue={value}
        onChange={e => e.target.value === '' && value && onChange('')} />
    </form>
  )
}

function Pages({ page, onChange }: { page: Page; onChange: (page: number, size: number) => void }) {
  const { text } = useApp()
  const last = Math.max(1, Math.ceil(page.total / page.size))
  const id = useId()
  return (
    <nav className="pages" aria-label={text.say('page', { n: page.page, m: last })}>
      <span role="status">{text.say('total', { n: text.amount(page.total) })}</span>
      <label htmlFor={id}>{text.say('page_size')}</label>
      <select id={id} value={page.size} onChange={e => onChange(1, Number(e.target.value))}>{[10, 25, 50, 100, 200].map(n => <option key={n}>{n}</option>)}</select>
      <button disabled={page.page <= 1} onClick={() => onChange(page.page - 1, page.size)}>{text.say('previous')}</button>
      <span>{text.say('page', { n: page.page, m: last })}</span>
      <button disabled={page.page >= last} onClick={() => onChange(page.page + 1, page.size)}>{text.say('next')}</button>
    </nav>
  )
}

const OPS: Record<string, Word> = { '=': 'op_eq', '!=': 'op_ne', contains: 'op_contains', '<': 'op_lt', '<=': 'op_le', '>': 'op_gt', '>=': 'op_ge', is_empty: 'op_empty', is_not_empty: 'op_filled' }

function opsFor(f: Field): string[] {
  if (f.type === 'reference' || f.type === 'boolean' || f.values.length) return ['=', '!=', 'is_empty', 'is_not_empty']
  if (f.type === 'text') return ['contains', '=', '!=', 'is_empty', 'is_not_empty']
  return ['=', '!=', '<', '<=', '>', '>=', 'is_empty', 'is_not_empty']
}

function Filters({ entity, ask, onChange }: { entity: string; ask: Ask; onChange: (filter: Condition[]) => void }) {
  const { meta, text } = useApp()
  const e = meta.entities[entity]!
  // The state is no field, but people filter by it as if it were one.
  const fields: Record<string, Field> = { ...e.fields }
  if (e.workflow) {
    fields.sys_state = { ...Object.values(e.fields)[0]!, type: 'text', label: text.say('state'), label_ar: text.say('state'), format: '', required: false, filter_by: {},
      values: Object.entries(e.workflow.states).map(([value, s]) => ({ value, label: s.label, label_ar: s.label_ar })) }
  }
  const [name, setName] = useState(Object.keys(fields)[0]!)
  const [op, setOp] = useState('')
  const [value, setValue] = useState<{ value: Value; label: string }>({ value: null, label: '' })
  const f = fields[name]!
  const chosen = opsFor(f).includes(op) ? op : opsFor(f)[0]!
  const needs = !chosen.startsWith('is_')
  const say = (c: Condition) => {
    const field = fields[c.field]
    const words = !field || c.op.startsWith('is_') ? '' : field.type === 'reference' ? `#${c.value}` : text.show(field, (c.value ?? null) as Value)
    return `${field ? text.label(field) : c.field} ${text.say(OPS[c.op] ?? 'op_eq')} ${words}`
  }
  return (
    <Menu label={<>{text.say('filter')}{ask.filter.length > 0 && <b className="count">{ask.filter.length}</b>}</>}>
      {ask.filter.length > 0 && <ul className="conditions">{ask.filter.map((c, i) => (
        <li key={JSON.stringify(c)}>{say(c)}<button className="plain" aria-label={`${text.say('remove')}: ${say(c)}`} onClick={() => onChange(ask.filter.filter((_, n) => n !== i))}>✕</button></li>
      ))}</ul>}
      <form onSubmit={s => {
        s.preventDefault()
        onChange([...ask.filter, needs ? { field: name, op: chosen, value: value.value } : { field: name, op: chosen }])
        setValue({ value: null, label: '' })
      }}>
        <Labelled label={text.say('field')}>{tie => (
          <select {...tie} value={name} onChange={s => {
            setName(s.target.value)
            setValue({ value: null, label: '' })
          }}>{Object.entries(fields).map(([n, x]) => <option key={n} value={n}>{text.label(x)}</option>)}</select>
        )}</Labelled>
        <Labelled label={text.say('condition')}>{tie => (
          <select {...tie} value={chosen} onChange={s => setOp(s.target.value)}>{opsFor(f).map(o => <option key={o} value={o}>{text.say(OPS[o]!)}</option>)}</select>
        )}</Labelled>
        {needs && <Labelled label={text.say('value')}>{tie => (
          <Control field={{ ...f, format: f.format === 'multiline' ? '' : f.format }} tie={{ ...tie, required: true }} value={value.value} onChange={(v, label = '') => setValue({ value: v, label })}
            reference={{ path: `options/${entity}/${name}`, parents: {}, closed: Object.keys(f.filter_by).length > 0, label: value.label }} />
        )}</Labelled>}
        <button className="main" disabled={needs && (value.value === null || value.value === '')}>{text.say('add_filter')}</button>
        {ask.filter.length > 0 && <button type="button" onClick={() => onChange([])}>{text.say('clear')}</button>}
      </form>
    </Menu>
  )
}

interface View { id: number; name: string; settings: Partial<Ask> }

function Views({ entity, ask, onAsk }: { entity: string; ask: Ask; onAsk: (ask: Ask) => void }) {
  const { text } = useApp()
  const views = useLoaded(() => api<View[]>('GET', `views/${entity}`), entity)
  const work = useWork()
  return (
    <Menu label={text.say('views')}>
      <Loaded of={views}>{list => <ul className="conditions">{list.map(v => (
        <li key={v.id}><button className="plain" dir="auto" onClick={() => onAsk({ ...readAsk(JSON.stringify(v.settings)), page: 1 })}>{v.name}</button>
          <button className="plain" aria-label={`${text.say('remove')}: ${v.name}`} disabled={work.busy} onClick={() => work.run(async () => views.set(await api('DELETE', `views/${entity}?id=${v.id}`)))}>✕</button></li>
      ))}</ul>}</Loaded>
      <Failure error={work.error} />
      <form onSubmit={e => {
        e.preventDefault()
        const form = e.currentTarget
        void work.run(async () => {
          views.set(await api('POST', `views/${entity}`, { name: new FormData(form).get('name'), settings: ask }))
          form.reset()
        })
      }}>
        <Labelled label={text.say('view_name')}>{tie => <input {...tie} name="name" required maxLength={80} dir="auto" />}</Labelled>
        <button disabled={work.busy}>{text.say('save_view')}</button>
      </form>
    </Menu>
  )
}

interface Imported { imported: number; lines: number; errors: { line: number; message: string; fields: Record<string, string> }[] }

function Import({ entity, onClose }: { entity: string; onClose: (done: boolean) => void }) {
  const { meta, text } = useApp()
  const e = meta.entities[entity]!
  const [file, setFile] = useState<File | null>(null)
  const [trial, setTrial] = useState(true)
  const [got, setGot] = useState<(Imported & { trial: boolean }) | null>(null)
  const work = useWork()
  return (
    <Dialog title={`${text.say('import')}: ${text.plural(e)}`} onClose={() => onClose((got?.imported ?? 0) > 0)}>
      <form onSubmit={s => {
        s.preventDefault()
        void work.run(async () => setGot({ ...await api<Imported>('POST', `records/${entity}/import`, { csv: await file!.text(), try: trial }), trial }))
      }}>
        <Labelled label="CSV" help={text.say('import_help', { n: Object.entries(e.fields).filter(([, f]) => f.writable).map(([n]) => n).join(', ') })}>
          {tie => <input {...tie} type="file" accept=".csv,text/csv" required onChange={s => {
            setFile(s.target.files?.[0] ?? null)
            setGot(null)
          }} />}
        </Labelled>
        <label className="check"><input type="checkbox" checked={trial} onChange={s => setTrial(s.target.checked)} />{text.say('try_first')}</label>
        <Failure error={work.error} />
        {got && (got.errors.length
          ? <div role="alert" className="box bad"><p>{text.say('import_bad')}</p><ul>{got.errors.map(x => (
            <li key={x.line}>{text.say('line', { n: x.line })}: {Object.entries(x.fields).map(([n, c]) => `${e.fields[n] ? text.label(e.fields[n]) : n}: ${text.wrong(c, e.fields[n])}`).join(' ') || x.message}</li>
          ))}</ul></div>
          : <p role="status" className="box good">{text.say(got.trial ? 'import_fine' : 'import_done', { n: got.imported, m: got.lines })}</p>)}
        <div className="actions"><button className="main" disabled={!file || work.busy}>{text.say(trial ? 'confirm' : 'import')}</button></div>
      </form>
    </Dialog>
  )
}

export function ListPage({ entity, at }: { entity: string; at: URL }) {
  const { meta, text } = useApp()
  const ask = readAsk(at.searchParams.get('table'))
  return (
    <>
      <h1>{text.plural(meta.entities[entity]!)}</h1>
      <Grid key={entity} entity={entity} ask={ask} onAsk={next => go(`/e/${entity}${query({ table: writeAsk(next) })}`, true)} />
    </>
  )
}
