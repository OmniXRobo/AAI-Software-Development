import { useId, useState } from 'react'
import { api, asked, query } from './api'
import { cells } from './custom'
import { Control } from './inputs'
import { iconOf, tone } from './look'
import { Dialog, Empty, Failure, Head, Icon, Labelled, Link, Loaded, Menu, State, useLoaded, useWork } from './parts'
import { go } from './route'
import { useApp, type Word } from './text'
import type { Ask, Behind, Condition, Entity, Field, Page, Row, Value } from './types'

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

export const recordTitle = (e: Entity, r: Row, text: { language: string; show: (f: Field, v: Value, n?: string) => string }) =>
  // Each part keeps its own direction of writing, so an Arabic date beside a Latin number stays readable.
  [r.number, ...(text.language === 'ar' && e.title_ar?.some(n => r.values[n]) ? e.title_ar : e.title).map(n => text.show(e.fields[n]!, r.values[n] ?? null, r.labels[n]))].filter(Boolean).map((x, _, all) => (all.length > 1 ? `\u2068${x}\u2069` : x)).join(' · ') || `#${r.id}`

export function Cell({ entity, name, row }: { entity: string; name: string; row: Row }) {
  const { meta, text } = useApp()
  const f = meta.entities[entity]!.fields[name]!
  const value = row.values[name] ?? null
  const own = cells[`${entity}.${name}`]
  if (own) return <>{own(value, row)}</>
  return <span dir="auto">{text.show(f, value, row.labels[name])}</span>
}

/** The table of one entity. The server pages, sorts, filters and searches. `fixed` limits it to the lines of one record. */
export function Grid({ entity, ask, onAsk, fixed, report }: { entity: string; ask: Ask; onAsk: (ask: Ask) => void; report?: string; fixed?: { field: string; id: number; open: boolean } }) {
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
    <section className={fixed ? 'inner' : 'card flush'} aria-label={text.plural(e)}>
      <div className="toolbar">
        <Search value={ask.q} onChange={q => change({ q })} />
        <Filters entity={entity} ask={ask} onChange={filter => change({ filter })} />
        <Menu look="btn plain" label={<><Icon name="eye" />{text.say('columns')}</>}>
          <fieldset><legend>{text.say('columns')}</legend>
            {Object.entries(e.fields).map(([n, f]) => (
              <label key={n} className="check"><input type="checkbox" checked={columns.includes(n)} disabled={columns.length === 1 && columns.includes(n)}
                onChange={() => onAsk({ ...ask, columns: Object.keys(e.fields).filter(c => (c === n ? !columns.includes(c) : columns.includes(c))) })} />{text.label(f)}</label>
            ))}
          </fieldset>
        </Menu>
        {ask.behind && !report && meta.reports[ask.behind.report] && <span className="chip">{text.say('records_of', { n: text.label(meta.reports[ask.behind.report]!) })}{ask.behind.group !== undefined && <> · <GroupName behind={ask.behind} /></>}
          <button className="btn plain icon small" aria-label={`${text.say('remove')}: ${text.label(meta.reports[ask.behind.report]!)}`} onClick={() => change({ behind: undefined })}><Icon name="close" /></button></span>}
        {!fixed && <Views entity={entity} ask={ask} onAsk={onAsk} />}
        <Files address={`records/${entity}/export`} given={{ ...Object.fromEntries(new URLSearchParams(asked({ ...full, sort: sorted, dir: falling ? 'desc' : 'asc', page: 0, size: 0 }))), columns: columns.join(','), report: report ?? '' }}
          plain={`/api/records/${entity}/export${asked({ ...full, page: 0, size: 0 })}`} />
        {e.can.create && !fixed && !report && <button className="btn plain" onClick={() => setImporting(true)}><Icon name="upload" />{text.say('import')}</button>}
        {e.can.create && fixed?.open && <Link className="btn primary" to={fresh}><Icon name="plus" />{text.say('add')}</Link>}
      </div>
      <Loaded of={list}>{page => (
        <>
          <div className="scroll" tabIndex={0} role="region" aria-label={text.plural(e)}>
            <table className="cards">
              <thead><tr>{head.map(([c, label]) => (
                <th key={c} scope="col" className={amount(c) ? 'end' : ''} aria-sort={sorted === c ? (falling ? 'descending' : 'ascending') : undefined}>
                  <button onClick={() => change({ sort: c, dir: sorted === c && !falling ? 'desc' : 'asc' })}>
                    {label}<Icon name={sorted === c ? 'down' : 'sort'} />
                  </button>
                </th>
              ))}<th scope="col">{text.say('changed')}</th></tr></thead>
              <tbody>{page.items.map(r => (
                <tr key={r.id}>{head.map(([c, label], i) => {
                  const content = c === 'sys_number' ? r.number : c === 'sys_state' ? <State entity={entity} state={r.state} /> : <Cell entity={entity} name={c} row={r} />
                  return <td key={c} data-label={label} className={amount(c) ? 'end' : ''}>{i ? content : <Link to={`/e/${entity}/${r.id}`}>{c !== 'sys_number' && r.values[c] === null ? `#${r.id}` : content}</Link>}</td>
                })}<td className="quiet" data-label={text.say('changed')}>{text.time(r.updated_at)}</td></tr>
              ))}</tbody>
            </table>
          </div>
          {!page.items.length && (ask.q || ask.filter.length
            ? <Empty icon="search" action={<button className="btn" onClick={() => change({ q: '', filter: [] })}>{text.say('clear')}</button>}>{text.say('nothing_found')}</Empty>
            : <Empty icon={iconOf(entity)} action={e.can.create && (fixed?.open ?? true) && <Link className="btn" to={fresh}><Icon name="plus" />{text.say('add')}: {text.label(e)}</Link>}>{text.say('nothing')}</Empty>)}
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

/** The group of a report in words; a reference shows only its number until the table shows its name. */
function GroupName({ behind }: { behind: Behind }) {
  const { meta, text } = useApp()
  const r = meta.reports[behind.report]!
  const e = meta.entities[r.entity]!
  const f = e.fields[r.group_by]
  if (behind.group === '') return <>{text.say('none_value')}</>
  if (r.group_by === 'sys_state') return <>{e.workflow?.states[behind.group!] ? text.label(e.workflow.states[behind.group!]!) : behind.group}</>
  return <span dir="auto">{!f || r.by ? behind.group : f.type === 'reference' ? `${text.label(f)} #${behind.group}` : text.show(f, behind.group!)}</span>
}

const KINDS: Record<string, string> = { xlsx: 'Excel', pdf: 'PDF' }

/** What is on the screen as a file: the same rows, columns and order. */
export function Files({ address, given = {}, plain }: { address: string; given?: Record<string, string>; plain?: string }) {
  const { meta, text } = useApp()
  const kinds = meta.exports ?? []
  if (!kinds.length) return plain ? <a className="btn plain" href={plain} download><Icon name="download" />{text.say('export')}</a> : null
  return (
    <Menu look="btn plain" wide={false} label={<><Icon name="download" />{text.say('export')}</>}>
      {kinds.map(k => <a key={k} className="item" href={`/api/${address}${query({ ...given, format: k, language: text.language })}`} download><Icon name="report" />{KINDS[k] ?? k}</a>)}
      {plain && <a className="item" href={plain} download><Icon name="download" />CSV</a>}
    </Menu>
  )
}

function Search({ value, onChange }: { value: string; onChange: (q: string) => void }) {
  const { text } = useApp()
  return (
    <form role="search" className="grow" key={value} onSubmit={e => {
      e.preventDefault()
      onChange(String(new FormData(e.currentTarget).get('q') ?? '').trim())
    }}>
      <span className="with"><Icon name="search" /><input name="q" className="input" type="search" dir="auto" aria-label={text.say('search')} placeholder={text.say('search')} defaultValue={value}
        onChange={e => e.target.value === '' && value && onChange('')} /></span>
    </form>
  )
}

function Pages({ page, onChange }: { page: Page; onChange: (page: number, size: number) => void }) {
  const { text } = useApp()
  const last = Math.max(1, Math.ceil(page.total / page.size))
  const id = useId()
  return (
    <nav className="pager" aria-label={text.say('page', { n: page.page, m: last })}>
      <span role="status">{text.say('total', { n: text.amount(page.total) })}</span>
      <span className="row"><label htmlFor={id}>{text.say('page_size')}</label>
      <select id={id} className="input small" value={page.size} onChange={e => onChange(1, Number(e.target.value))}>{[10, 25, 50, 100, 200].map(n => <option key={n}>{n}</option>)}</select></span>
      <span className="row"><button className="btn small" disabled={page.page <= 1} onClick={() => onChange(page.page - 1, page.size)}><Icon name="back" turn />{text.say('previous')}</button>
      <span>{text.say('page', { n: page.page, m: last })}</span>
      <button className="btn small" disabled={page.page >= last} onClick={() => onChange(page.page + 1, page.size)}>{text.say('next')}<Icon name="next" turn /></button></span>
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
    <Menu look="btn plain" label={<><Icon name="filter" />{text.say('filter')}{ask.filter.length > 0 && <b className="count">{ask.filter.length}</b>}</>}>
      {ask.filter.length > 0 && <ul className="conditions">{ask.filter.map((c, i) => (
        <li key={JSON.stringify(c)}>{say(c)}<button className="btn plain icon small" aria-label={`${text.say('remove')}: ${say(c)}`} onClick={() => onChange(ask.filter.filter((_, n) => n !== i))}><Icon name="close" /></button></li>
      ))}</ul>}
      <form className="stack" onSubmit={s => {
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
        <div className="row"><button className="btn primary small" disabled={needs && (value.value === null || value.value === '')}>{text.say('add_filter')}</button>
        {ask.filter.length > 0 && <button type="button" className="btn small" onClick={() => onChange([])}>{text.say('clear')}</button>}</div>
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
    <Menu look="btn plain" label={<><Icon name="star" />{text.say('views')}</>}>
      <Loaded of={views}>{list => <ul className="conditions">{list.map(v => (
        <li key={v.id}><button className="btn plain small" dir="auto" onClick={() => onAsk({ ...readAsk(JSON.stringify(v.settings)), page: 1 })}>{v.name}</button>
          <button className="btn plain icon small" aria-label={`${text.say('remove')}: ${v.name}`} disabled={work.busy} onClick={() => work.run(async () => views.set(await api('DELETE', `views/${entity}?id=${v.id}`)))}><Icon name="close" /></button></li>
      ))}</ul>}</Loaded>
      <Failure error={work.error} />
      <form className="stack" onSubmit={e => {
        e.preventDefault()
        const form = e.currentTarget
        void work.run(async () => {
          views.set(await api('POST', `views/${entity}`, { name: new FormData(form).get('name'), settings: ask }))
          form.reset()
        })
      }}>
        <Labelled label={text.say('view_name')}>{tie => <input {...tie} name="name" required maxLength={80} dir="auto" />}</Labelled>
        <button className="btn small" disabled={work.busy}><Icon name="save" />{text.say('save_view')}</button>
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
      <form className="stack" onSubmit={s => {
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
          ? <div role="alert" className="banner bad"><Icon name="error" /><div><p>{text.say('import_bad')}</p><ul>{got.errors.map(x => (
            <li key={x.line}>{text.say('line', { n: x.line })}: {Object.entries(x.fields).map(([n, c]) => `${e.fields[n] ? text.label(e.fields[n]) : n}: ${text.wrong(c, e.fields[n])}`).join(' ') || x.message}</li>
          ))}</ul></div></div>
          : <div role="status" className="banner good"><Icon name="done" /><div>{text.say(got.trial ? 'import_fine' : 'import_done', { n: got.imported, m: got.lines })}</div></div>)}
        <footer className="row end"><button className="btn primary" disabled={!file || work.busy}>{text.say(trial ? 'confirm' : 'import')}</button></footer>
      </form>
    </Dialog>
  )
}

/** The records as cards, one column for each state. A step is taken on the page of the record, where its rules are checked. */
function Lanes({ entity, q }: { entity: string; q: string }) {
  const { meta, text } = useApp()
  const e = meta.entities[entity]!
  const states = Object.entries(e.workflow!.states)
  const lanes = useLoaded(() => Promise.all(states.map(([s]) => api<Page>('GET', `records/${entity}${asked({ ...START, q, filter: [{ field: 'sys_state', op: '=', value: s }] })}`))), `${entity}${q}`)
  const shown = e.screen.columns.filter(c => !e.title.includes(c)).slice(0, 2)
  return (
    <Loaded of={lanes}>{all => (
      <div className="board" tabIndex={0} role="region" aria-label={text.plural(e)}>{states.map(([s, state], i) => (
        <section key={s} className="lane" aria-label={text.label(state)}>
          <header><span className={`chip ${tone(s, state.final)}`}>{text.label(state)}</span><span className="count">{text.amount(all[i]!.total)}</span></header>
          {all[i]!.items.map(r => (
            <Link key={r.id} to={`/e/${entity}/${r.id}`} className="card"><b dir="auto">{recordTitle(e, r, text)}</b>
              {shown.map(c => <small key={c}>{text.label(e.fields[c]!)}: <Cell entity={entity} name={c} row={r} /></small>)}<small>{text.time(r.updated_at)}</small></Link>
          ))}
          {all[i]!.total === 0 && <p className="quiet">{text.say('nothing')}</p>}
          {all[i]!.total > all[i]!.items.length && <Link to={`/e/${entity}${query({ table: writeAsk({ ...START, q, filter: [{ field: 'sys_state', op: '=', value: s }] }) })}`}>{text.say('more_records', { n: all[i]!.total - all[i]!.items.length })}</Link>}
        </section>
      ))}</div>
    )}</Loaded>
  )
}

export function ListPage({ entity, at }: { entity: string; at: URL }) {
  const { meta, text } = useApp()
  const e = meta.entities[entity]!
  const module = meta.modules.find(m => m.entities.includes(entity))
  const ask = readAsk(at.searchParams.get('table'))
  const board = Boolean(e.workflow) && at.searchParams.get('view') === 'board'
  const open = (next: Ask, asBoard: boolean) => go(`/e/${entity}${query({ table: writeAsk(next), view: asBoard ? 'board' : '' })}`, true)
  return (
    <>
      <Head title={text.plural(e)} crumbs={[['/', text.say('home')], ...(module ? [['', text.label(module)] as [string, string]] : [])]}>
        {e.workflow && <div className="group" role="group" aria-label={text.say('view')}>
          <button className="btn" aria-pressed={!board} onClick={() => open(ask, false)}>{text.say('as_table')}</button><button className="btn" aria-pressed={board} onClick={() => open(ask, true)}>{text.say('board')}</button>
        </div>}
        {e.can.create && <Link className="btn primary" to={`/e/${entity}/new`}><Icon name="plus" />{text.say('add')}</Link>}
      </Head>
      {board ? <Lanes entity={entity} q={ask.q} /> : <Grid key={entity} entity={entity} ask={ask} onAsk={next => open(next, false)} />}
    </>
  )
}
