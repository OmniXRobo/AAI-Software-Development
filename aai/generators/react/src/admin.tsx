import { useState } from 'react'
import { api, query } from './api'
import { Files } from './grid'
import { Dialog, Empty, Failure, Head, Icon, Labelled, Loaded, useLoaded, useWork } from './parts'
import { localTime, useApp, utcTime, type Word } from './text'

interface User { id: number; username: string; name: string; active: boolean; admin: boolean; org: number | null; roles: { role: string; until: string | null; granted_by: string }[]; limits?: Record<string, number[]>; employee_no?: string; code?: boolean; locked?: boolean }
interface Limit { entity: string; plural: string; plural_ar: string; required: boolean; above: string[]; items: { id: number; label: string; above: Record<string, number | null> }[] }
interface Unit { id: number; kind: string; code: string; name: string; name_ar: string; parent: number | null }

export function PeoplePage() {
  const { meta, text } = useApp()
  const units = useLoaded(() => api<Unit[]>('GET', 'units'), 'units')
  const users = useLoaded(() => api<User[]>('GET', 'users'), 'users')
  const [user, setUser] = useState<User | 'new' | null>(null)
  const [unit, setUnit] = useState<Unit | 'new' | null>(null)
  const named = (u: Unit | undefined) => (u ? `${u.code} ${text.language === 'ar' && u.name_ar ? u.name_ar : u.name}` : '')
  return (
    <>
      <Head title={text.say('people')} crumbs={[['/', text.say('home')], ['', text.say('administration')]]} />
      <Loaded of={units}>{all => (
        <>
          <section className="card flush"><header className="pad"><h2>{text.say('users')}</h2><button className="btn primary" onClick={() => setUser('new')}><Icon name="plus" />{text.say('add')}: {text.say('person_short')}</button></header>
            <Loaded of={users}>{list => (
              <div className="scroll" tabIndex={0} role="region" aria-label={text.say('users')}><table className="cards">
                <thead><tr>{(['username', 'name', 'unit', 'roles', 'active'] as Word[]).map(w => <th key={w} scope="col">{text.say(w)}</th>)}</tr></thead>
                <tbody>{list.map(u => (
                  <tr key={u.id}><td data-label={text.say('username')}><button className="link" onClick={() => setUser(u)}>{u.username}</button></td><td data-label={text.say('name')} dir="auto">{u.name}</td><td data-label={text.say('unit')} dir="auto">{named(all.find(x => x.id === u.org))}</td>
                    <td data-label={text.say('roles')}>{[...(u.admin ? [text.say('admin')] : []), ...u.roles.map(r => (meta.roles[r.role] ? text.label(meta.roles[r.role]!) : r.role) + (r.until ? ` (${text.say('until')} ${text.time(r.until)})` : ''))].join(', ')}</td>
                    <td data-label={text.say('active')}><span className={`chip ${u.active ? 'good' : ''}`}>{text.say(u.active ? 'yes' : 'no')}</span></td></tr>
                ))}</tbody></table></div>
            )}</Loaded>
          </section>
          <section className="card flush"><header className="pad"><h2>{text.say('units')}</h2><button className="btn primary" onClick={() => setUnit('new')}><Icon name="plus" />{text.say('add')}: {text.say('unit')}</button></header>
            <div className="scroll" tabIndex={0} role="region" aria-label={text.say('units')}><table className="cards">
              <thead><tr>{(['code', 'name', 'kind', 'parent'] as Word[]).map(w => <th key={w} scope="col">{text.say(w)}</th>)}</tr></thead>
              <tbody>{all.map(u => (
                <tr key={u.id}><td data-label={text.say('code')}><button className="link" onClick={() => setUnit(u)}>{u.code}</button></td><td data-label={text.say('name')} dir="auto">{text.language === 'ar' && u.name_ar ? u.name_ar : u.name}</td><td data-label={text.say('kind')}>{text.maybe(u.kind)}</td><td data-label={text.say('parent')} dir="auto">{named(all.find(x => x.id === u.parent))}</td></tr>
              ))}</tbody></table></div>
          </section>
          {user && <UserForm user={user === 'new' ? null : user} units={all} named={named} onClose={next => {
            setUser(null)
            if (next) users.set(next)
          }} />}
          {unit && <UnitForm unit={unit === 'new' ? null : unit} units={all} named={named} onClose={next => {
            setUnit(null)
            if (next) units.set(next)
          }} />}
        </>
      )}</Loaded>
    </>
  )
}

function UserForm({ user, units, named, onClose }: { user: User | null; units: Unit[]; named: (u: Unit) => string; onClose: (next?: User[]) => void }) {
  const { meta, text } = useApp()
  const own = user?.id === meta.person.id
  const [roles, setRoles] = useState<Record<string, string>>(Object.fromEntries((user?.roles ?? []).map(r => [r.role, r.until ? localTime(r.until, text.timezone) : ''])))
  const kinds = useLoaded(() => (meta.limited ? api<Limit[]>('GET', 'limits') : Promise.resolve([])), 'limits')
  const [limits, setLimits] = useState<Record<string, number[]>>(user?.limits ?? {})
  const work = useWork()
  const wrong = (n: string) => work.error?.fields[n] && text.wrong(work.error.fields[n])
  return (
    <Dialog title={user ? user.username : `${text.say('add')}: ${text.say('person_short')}`} onClose={() => onClose()}>
      <form className="stack" onSubmit={e => {
        e.preventDefault()
        const data = new FormData(e.currentTarget)
        const body = {
          username: data.get('username'), name: data.get('name'), org: data.get('org') ? Number(data.get('org')) : null, active: data.has('active'), admin: data.has('admin'), password: data.get('password'), ...(user?.locked ? { unlock: data.has('unlock') } : {}),
          roles: Object.entries(roles).map(([role, until]) => ({ role, until: until ? utcTime(until, text.timezone) : null })),
          ...(meta.limited ? { limits } : {}), ...(meta.codes ? { employee_no: data.get('employee_no'), clear_code: data.has('clear_code') } : {}),
        }
        void work.run(async () => onClose(await api<User[]>(user ? 'PUT' : 'POST', user ? `users/${user.id}` : 'users', body)))
      }}>
        {own && <div className="banner warn"><Icon name="warn" /><div>{text.say('own_account')}</div></div>}
        <fieldset disabled={own} className="fields c2">
          {!user && <Labelled label={text.say('username')} required error={wrong('username')}>{tie => <input {...tie} name="username" autoComplete="off" pattern="[a-zA-Z0-9][a-zA-Z0-9._\-]+" maxLength={60} />}</Labelled>}
          <Labelled label={text.say('name')} required error={wrong('name')}>{tie => <input {...tie} name="name" dir="auto" maxLength={120} defaultValue={user?.name} />}</Labelled>
          <Labelled label={text.say('unit')} error={wrong('org')}>{tie => <select {...tie} name="org" defaultValue={user?.org ?? ''}><option value="">–</option>{units.map(u => <option key={u.id} value={u.id}>{named(u)}</option>)}</select>}</Labelled>
          <Labelled label={text.say('password')} required={!user} help={text.say(user ? 'password_optional' : 'password_help')} error={wrong('password')}>{tie => <input {...tie} name="password" type="password" autoComplete="new-password" />}</Labelled>
          {meta.codes && <Labelled label={text.say('employee_no')} error={wrong('employee_no')}>{tie => <input {...tie} name="employee_no" autoComplete="off" maxLength={20} defaultValue={user?.employee_no} />}</Labelled>}
          {user?.code && <label className="check"><input type="checkbox" name="clear_code" />{text.say('clear_code')}</label>}
          {user?.locked && <label className="check"><input type="checkbox" name="unlock" />{text.say('unlock')}</label>}
          <label className="check"><input type="checkbox" name="active" defaultChecked={user?.active ?? true} />{text.say('active')}</label>
          <label className="check"><input type="checkbox" name="admin" defaultChecked={user?.admin ?? false} />{text.say('admin')}</label>
          <fieldset className="wide"><legend>{text.say('roles')}</legend>{Object.entries(meta.roles).filter(([k, r]) => !r.closed || k in roles).map(([k, r]) => (
            <div key={k} className="role"><label className="check"><input type="checkbox" checked={k in roles} onChange={() => setRoles(k in roles ? Object.fromEntries(Object.entries(roles).filter(([n]) => n !== k)) : { ...roles, [k]: '' })} />{text.label(r)}</label>
              {k in roles && <input type="datetime-local" aria-label={`${text.label(r)}: ${text.say('until')}`} value={roles[k]} className="input" onChange={e => setRoles({ ...roles, [k]: e.target.value })} />}</div>
          ))}</fieldset>
          <Loaded of={kinds}>{list => <>{list.map(k => <LimitChoice key={k.entity} kind={k} chosen={limits} error={wrong(`limits.${k.entity}`) || undefined} onChange={ids => setLimits(narrowed(list, { ...limits, [k.entity]: ids }))} />)}</>}</Loaded>
        </fieldset>
        <Failure error={work.error} />
        <footer className="row end"><button type="button" className="btn" onClick={() => onClose()}>{text.say('cancel')}</button><button className="btn primary" disabled={own || work.busy}>{text.say('save')}</button></footer>
      </form>
    </Dialog>
  )
}

/** The choices that lie below what is chosen of the kind above them, such as the areas of the chosen cities. */
function below(kind: Limit, chosen: Record<string, number[]>) {
  return kind.items.filter(i => kind.above.every(a => {
    const up = i.above[a]
    return up == null || !chosen[a]?.length || chosen[a].includes(0) || chosen[a].includes(up)
  }))
}

/** After a change, choices that no longer lie below a chosen one go away. */
export function narrowed(kinds: Limit[], chosen: Record<string, number[]>) {
  let next = chosen
  for (let i = 0; i < kinds.length; i++) {
    next = Object.fromEntries(Object.entries(next).map(([n, ids]) => {
      const kind = kinds.find(k => k.entity === n)
      const open = kind ? new Set(below(kind, next).map(x => x.id)) : new Set<number>()
      return [n, ids.filter(id => id === 0 || open.has(id))]
    }))
  }
  return next
}

function LimitChoice({ kind, chosen, error, onChange }: { kind: Limit; chosen: Record<string, number[]>; error?: string; onChange: (ids: number[]) => void }) {
  const { text } = useApp()
  const [find, setFind] = useState('')
  const ids = chosen[kind.entity] ?? []
  const all = ids.includes(0) || (!kind.required && ids.length === 0)
  const open = below(kind, chosen)
  const name = text.language === 'ar' ? kind.plural_ar : kind.plural
  const seen = open.filter(i => i.label.toLowerCase().includes(find.trim().toLowerCase()))
  return (
    <fieldset className="wide limit"><legend>{text.say('limited_to')}: {name}</legend>
      <label className="check"><input type="checkbox" checked={all} onChange={() => onChange(all ? [] : [0])} disabled={all && !kind.required && ids.length === 0} />{text.say('all_of', { n: name })}</label>
      {!ids.includes(0) && <>
        {open.length > 8 && <input className="input" type="search" value={find} aria-label={`${text.say('search')}: ${name}`} placeholder={text.say('search')} onChange={e => setFind(e.target.value)} />}
        <div className="limits">{seen.map(i => (
          <label key={i.id} className="check"><input type="checkbox" checked={ids.includes(i.id)} onChange={() => onChange(ids.includes(i.id) ? ids.filter(x => x !== i.id) : [...ids, i.id])} /><span dir="auto">{i.label}</span></label>
        ))}</div></>}
      {error && <small className="wrong" role="alert"><Icon name="warn" />{error}</small>}
    </fieldset>
  )
}

const ABOVE: Record<string, string[]> = { company: [], branch: ['company'], department: ['company', 'branch'] }

function UnitForm({ unit, units, named, onClose }: { unit: Unit | null; units: Unit[]; named: (u: Unit) => string; onClose: (next?: Unit[]) => void }) {
  const { text } = useApp()
  const [kind, setKind] = useState(unit?.kind ?? 'company')
  const work = useWork()
  const wrong = (n: string) => work.error?.fields[n] && text.wrong(work.error.fields[n])
  const above = units.filter(u => ABOVE[kind]?.includes(u.kind))
  return (
    <Dialog title={unit ? named(unit) : `${text.say('add')}: ${text.say('unit')}`} onClose={() => onClose()}>
      <form className="stack" onSubmit={e => {
        e.preventDefault()
        const data = new FormData(e.currentTarget)
        void work.run(async () => onClose(await api<Unit[]>(unit ? 'PUT' : 'POST', unit ? `units/${unit.id}` : 'units',
          { kind, code: data.get('code'), name: data.get('name'), name_ar: data.get('name_ar'), parent: data.get('parent') ? Number(data.get('parent')) : null })))
      }}>
        <div className="fields c2">
          <Labelled label={text.say('kind')} error={wrong('kind')}>{tie => <select {...tie} value={kind} disabled={Boolean(unit)} onChange={e => setKind(e.target.value)}>{Object.keys(ABOVE).map(k => <option key={k} value={k}>{text.maybe(k)}</option>)}</select>}</Labelled>
          {kind !== 'company' && <Labelled label={text.say('parent')} required error={wrong('parent')}>{tie => <select {...tie} name="parent" defaultValue={unit?.parent ?? ''}><option value="">{text.say('choose')}</option>{above.map(u => <option key={u.id} value={u.id}>{named(u)}</option>)}</select>}</Labelled>}
          <Labelled label={text.say('code')} required error={wrong('code')}>{tie => <input {...tie} name="code" maxLength={30} defaultValue={unit?.code} />}</Labelled>
          <Labelled label={text.say('name')} required error={wrong('name')}>{tie => <input {...tie} name="name" dir="auto" maxLength={120} defaultValue={unit?.name} />}</Labelled>
          <Labelled label={text.say('name_ar')}>{tie => <input {...tie} name="name_ar" dir="auto" maxLength={120} defaultValue={unit?.name_ar} />}</Labelled>
        </div>
        <Failure error={work.error} />
        <footer className="row end"><button type="button" className="btn" onClick={() => onClose()}>{text.say('cancel')}</button><button className="btn primary" disabled={work.busy}>{text.say('save')}</button></footer>
      </form>
    </Dialog>
  )
}

interface Log { total: number; items: { id: number; at: string; username: string; entity: string; record_id: number | null; action: string; request: string }[] }

export function AuditPage() {
  const { meta, text } = useApp()
  const [page, setPage] = useState(1)
  const [only, setOnly] = useState({ username: '', action: '', from: '', to: '' })
  const set = (change: Partial<typeof only>) => {
    setPage(1)
    setOnly({ ...only, ...change })
  }
  const log = useLoaded(() => api<Log>('GET', `audit${query({ ...only, page: String(page) })}`), JSON.stringify([only, page]))
  return (
    <>
      <Head title={text.say('audit_all')} crumbs={[['/', text.say('home')], ['', text.say('administration')]]}><Files address="audit/export" given={only} /></Head>
      <div className="toolbar scope" role="group" aria-label={text.say('filter')}>
        <Labelled label={text.say('username')}>{tie => <input {...tie} dir="ltr" autoCapitalize="none" defaultValue={only.username} onBlur={e => e.target.value !== only.username && set({ username: e.target.value })} onKeyDown={e => e.key === 'Enter' && set({ username: e.currentTarget.value })} />}</Labelled>
        {(['from', 'to'] as const).map(n => <Labelled key={n} label={text.say(n === 'to' ? 'to_day' : 'from')}>{tie => <input {...tie} type="date" value={only[n]} onChange={e => set({ [n]: e.target.value })} />}</Labelled>)}
        <label className="check"><input type="checkbox" checked={only.action !== ''} onChange={e => set({ action: e.target.checked ? 'refused' : '' })} />{text.say('refused_only')}</label>
      </div>
      <Loaded of={log}>{l => (
        <section className="card flush">
          <div className="scroll" tabIndex={0} role="region" aria-label={text.say('audit_all')}><table className="cards">
            <thead><tr>{(['time', 'username', 'action', 'record', 'address'] as Word[]).map(w => <th key={w} scope="col">{text.say(w)}</th>)}</tr></thead>
            <tbody>{l.items.map(a => <tr key={a.id}><td data-label={text.say('time')}>{text.time(a.at)}</td><td data-label={text.say('username')}>{a.username}</td><td data-label={text.say('action')}>{text.maybe(a.action)}</td><td data-label={text.say('record')}>{meta.entities[a.entity] ? text.label(meta.entities[a.entity]!) : a.entity} {a.record_id}</td><td data-label={text.say('address')}><bdi dir="ltr">{a.request}</bdi></td></tr>)}</tbody>
          </table></div>
          <nav className="pager" aria-label={text.say('audit_all')}><span role="status">{text.say('total', { n: text.amount(l.total) })}</span>
            <span className="row"><button className="btn small" disabled={page === 1} onClick={() => setPage(page - 1)}><Icon name="back" turn />{text.say('previous')}</button><button className="btn small" disabled={page * 100 >= l.total} onClick={() => setPage(page + 1)}>{text.say('next')}<Icon name="next" turn /></button></span></nav>
        </section>
      )}</Loaded>
    </>
  )
}

export function PasswordForm({ onDone }: { onDone: () => void }) {
  const { text } = useApp()
  const work = useWork()
  return (
    <form className="stack" onSubmit={e => {
      e.preventDefault()
      const form = e.currentTarget
      const data = new FormData(form)
      void work.run(async () => {
        await api('POST', 'password', { old: data.get('old'), new: data.get('new') })
        form.reset()
        onDone()
      })
    }}>
      <Labelled label={text.say('old_password')} required error={work.error?.fields.old && text.say('invalid')}>{tie => <input {...tie} name="old" type="password" autoComplete="current-password" />}</Labelled>
      <Labelled label={text.say('new_password')} required help={text.say('password_help')} error={work.error?.fields.password && text.say('invalid')}>{tie => <input {...tie} name="new" type="password" autoComplete="new-password" />}</Labelled>
      {!Object.keys(work.error?.fields ?? {}).length && <Failure error={work.error} />}
      <button className="btn primary" disabled={work.busy}>{text.say('change_password')}</button>
    </form>
  )
}

export function AccountPage() {
  const { meta, text, tell } = useApp()
  const work = useWork()
  return (
    <>
      <Head title={text.say('account')} note={<span dir="auto">{meta.person.name}</span>} crumbs={[['/', text.say('home')]]} />
      <div className="cols"><section className="card stack"><h2>{text.say('change_password')}</h2><PasswordForm onDone={() => tell(text.say('saved'))} /></section>
      {meta.codes && <CodeForm />}
      <section className="card stack"><h2>{text.say('substitute')}</h2><p>{text.say('substitute_help')}</p>
        <form className="stack" onSubmit={e => {
          e.preventDefault()
          const form = e.currentTarget
          const data = new FormData(form)
          void work.run(async () => {
            await api('POST', 'substitute', { username: String(data.get('username')).trim().toLowerCase(), until: utcTime(String(data.get('until')), text.timezone) })
            form.reset()
            tell(text.say('saved'))
          })
        }}>
          <Labelled label={text.say('person')} required error={work.error?.fields.username && text.say('not_found')}>{tie => <input {...tie} name="username" autoComplete="off" />}</Labelled>
          <Labelled label={text.say('until')} required error={work.error?.fields.until && text.say('invalid')}>{tie => <input {...tie} name="until" type="datetime-local" />}</Labelled>
          {!Object.keys(work.error?.fields ?? {}).length && <Failure error={work.error} />}
          <button className="btn primary" disabled={work.busy}>{text.say('save')}</button>
        </form>
      </section>{meta.defects && <ProblemForm />}</div>
    </>
  )
}

/** Everybody sets the own authentication code. The page never shows one. */
function CodeForm() {
  const { meta, text, tell } = useApp()
  const [has, setHas] = useState(meta.has_code)
  const work = useWork()
  return (
    <section className="card stack"><h2>{text.say('auth_code')}</h2><p>{text.say(has ? 'code_is_set' : 'code_not_set')}</p>
      <form className="stack" onSubmit={e => {
        e.preventDefault()
        const form = e.currentTarget
        const data = new FormData(form)
        void work.run(async () => {
          await api('POST', 'code', { old: data.get('old'), code: data.get('code') })
          form.reset()
          setHas(true)
          tell(text.say('saved'))
        })
      }}>
        <Labelled label={text.say('old_password')} required error={work.error?.fields.old && text.say('invalid')}>{tie => <input {...tie} name="old" type="password" autoComplete="current-password" />}</Labelled>
        <Labelled label={text.say('auth_code_new')} required help={text.say('auth_code_help')} error={work.error?.fields.code && text.refusal(work.error)}>{tie => <input {...tie} name="code" type="password" inputMode="numeric" autoComplete="off" maxLength={12} />}</Labelled>
        {!Object.keys(work.error?.fields ?? {}).length && <Failure error={work.error} />}
        <button className="btn primary" disabled={work.busy}>{text.say('save')}</button>
      </form>
    </section>
  )
}

interface Defect { analysis: string | null; analysis_by: string | null; analysis_at: string | null; id: number; number: string; kind: string; severity: string; state: string; place: string; title: string; detail: string; times: number; first_at: string; last_at: string
  told_by: string; program: string; solved_in: string | null; solved_by: string | null; note: string | null; next: string[] }

/** Errors of the application, each once with its number of times. */
export function DefectsPage() {
  const { text } = useApp()
  const [page, setPage] = useState(1)
  const [state, setState] = useState('open')
  const all = useLoaded(() => api<{ items: Defect[]; total: number; can_work: boolean }>('GET', `defects?page=${page}&state=${state}`), `${state} ${page}`)
  return (
    <>
      <Head title={text.say('defects')} crumbs={[['/', text.say('home')], ['', text.say('administration')]]}>
        <select className="input" aria-label={text.say('state')} value={state} onChange={e => {
          setPage(1)
          setState(e.target.value)
        }}>{['open', 'new', 'in_work', 'solved', 'confirmed'].map(s => <option key={s} value={s}>{text.maybe(`defect_${s}`)}</option>)}</select>
      </Head>
      <Loaded of={all}>{l => (l.items.length === 0 ? <section className="card"><Empty icon="done">{text.say('no_defects')}</Empty></section> : <>
        {l.items.map(d => <DefectCard key={`${d.id} ${d.state} ${d.severity}`} defect={d} work={l.can_work} onDone={() => void all.again()} />)}
        <nav className="pager" aria-label={text.say('defects')}><span role="status">{text.say('total', { n: text.amount(l.total) })}</span>
          <span className="row"><button className="btn small" disabled={page === 1} onClick={() => setPage(page - 1)}><Icon name="back" turn />{text.say('previous')}</button><button className="btn small" disabled={page * 25 >= l.total} onClick={() => setPage(page + 1)}>{text.say('next')}<Icon name="next" turn /></button></span></nav>
      </>)}</Loaded>
    </>
  )
}

function DefectCard({ defect: d, work: may, onDone }: { defect: Defect; work: boolean; onDone: () => void }) {
  const { text, tell } = useApp()
  const work = useWork()
  const severity = (s: string) => text.maybe(`severity_${s}`)
  return (
    <section className="card stack"><h2>{d.number} · <span dir="auto">{d.title}</span></h2>
      <p className="quiet">{[severity(d.severity), text.maybe(`defect_${d.state}`), text.say('times', { n: d.times }), text.say('last_seen', { n: text.time(d.last_at) }), d.told_by, d.solved_in && text.say('solved_in', { n: d.solved_in, m: d.solved_by ?? '' })].filter(Boolean).join(' · ')}</p>
      {d.note && <p dir="auto">{d.note}</p>}
      <details><summary>{text.say('details')}</summary><pre dir="ltr" tabIndex={0}>{d.place}{'\n'}{d.detail}{'\n'}{d.program}</pre></details>
      {d.analysis && <div className="banner info"><Icon name="info" /><div><p><b>{text.say('analysis')}</b> <span className="quiet">({d.analysis_by === 'rules' ? text.say('by_rules') : d.analysis_by}, {text.time(d.analysis_at!)})</span></p><p dir="auto" className="lines">{d.analysis}</p></div></div>}
      {may && <div className="row"><button className="btn small" disabled={work.busy} onClick={() => void work.run(async () => {
        await api('POST', `defects/${d.id}/analysis`)
        onDone()
      })}><Icon name="search" />{text.say(d.analysis ? 'analyse_again' : 'analyse')}</button></div>}
      {may && d.state !== 'confirmed' && <form className="stack" onSubmit={e => {
        e.preventDefault()
        const data = new FormData(e.currentTarget, (e.nativeEvent as SubmitEvent).submitter)
        void work.run(async () => {
          await api('POST', `defects/${d.id}/status`, Object.fromEntries(data))
          tell(text.say('saved'))
          onDone()
        })
      }}>
        <div className="fields c3">
          <Labelled label={text.say('severity')}>{tie => <select {...tie} name="severity" defaultValue={d.severity}>{['critical', 'high', 'medium', 'low'].map(s => <option key={s} value={s}>{severity(s)}</option>)}</select>}</Labelled>
          <Labelled label={text.say('comment')} error={work.error?.fields.note && text.say('needs_comment')}>{tie => <input {...tie} name="note" maxLength={400} dir="auto" />}</Labelled>
          {d.next.includes('solved') && <Labelled label={text.say('version')} error={work.error?.fields.version && text.say('needs_version')}>{tie => <input {...tie} name="version" maxLength={60} dir="ltr" />}</Labelled>}
        </div>
        {!Object.keys(work.error?.fields ?? {}).length && <Failure error={work.error} />}
        <div className="row end"><button className="btn" name="state" value="" disabled={work.busy}>{text.say('save')}</button>
          {d.next.map(s => <button key={s} className="btn" name="state" value={s} disabled={work.busy}>{text.maybe(`defect_${s}`)}</button>)}</div>
      </form>}
    </section>
  )
}

/** Anybody can tell about a problem. */
export function ProblemForm() {
  const { text } = useApp()
  const [number, setNumber] = useState(0)
  const work = useWork()
  return (
    <section className="card stack"><h2>{text.say('tell_problem')}</h2>
      {number > 0 && <p role="status">{text.say('problem_told', { n: `DEF-${number}` })}</p>}
      <form className="stack" onSubmit={e => {
        e.preventDefault()
        const form = e.currentTarget
        const data = new FormData(form)
        void work.run(async () => {
          setNumber((await api<{ number: number }>('POST', 'defects', { kind: 'report', text: data.get('text'), place: '' })).number)
          form.reset()
        })
      }}>
        <Labelled label={text.say('problem')} required help={text.say('problem_help')} error={work.error?.fields.text && text.say('needs_comment')}>{tie => <textarea {...tie} name="text" rows={3} maxLength={400} dir="auto" />}</Labelled>
        {!Object.keys(work.error?.fields ?? {}).length && <Failure error={work.error} />}
        <button className="btn primary" disabled={work.busy}>{text.say('send')}</button>
      </form>
    </section>
  )
}

interface Setting { name: string; label: string; label_ar: string; help: string; help_ar: string; minimum: number; maximum: number; second_person: boolean; value: number; source: string; wanted: number | null; wanted_source: string; wanted_by: string; can_change: boolean; can_confirm: boolean }

interface RoleRights { key: string; label: string; label_ar: string; active: boolean; people: number; rights: string[]; changed: string[] }
interface AllRights { roles: RoleRights[]; rights: { key: string; group: string; group_ar: string; label: string; label_ar: string }[]; conflicts: { rights: string[]; message: string; message_ar: string }[] }

/** What each role may do. A change counts at once, also for people who are signed in. */
export function RolesPage() {
  const { text } = useApp()
  const all = useLoaded(() => api<AllRights>('GET', 'roles'), 'roles')
  const [chosen, setChosen] = useState('')
  return (
    <>
      <Head title={text.say('role_rights')} crumbs={[['/', text.say('home')], ['', text.say('administration')]]} />
      <Loaded of={all}>{a => {
        const role = a.roles.find(r => r.key === chosen) ?? a.roles[0]
        return role && (
          <>
            <div className="card row wrap">
              <Labelled label={text.say('role')}>{tie => <select {...tie} value={role.key} onChange={e => setChosen(e.target.value)}>{a.roles.map(r => <option key={r.key} value={r.key}>{text.label(r)}{r.active ? '' : ` (${text.say('closed_role')})`}</option>)}</select>}</Labelled>
              <p className="quiet">{text.say('role_people', { n: text.amount(role.people) })}{role.changed.length > 0 && ` · ${text.say('role_changed', { n: text.amount(role.changed.length) })}`}</p>
            </div>
            <RoleForm key={`${role.key} ${role.active} ${role.rights.join()}`} all={a} role={role} onDone={all.set} />
          </>
        )
      }}</Loaded>
    </>
  )
}

function RoleForm({ all, role, onDone }: { all: AllRights; role: RoleRights; onDone: (all: AllRights) => void }) {
  const { text, tell } = useApp()
  const work = useWork()
  const [changes, setChanges] = useState<Record<string, boolean>>({})
  const [reason, setReason] = useState('')
  const has = (right: string) => changes[right] ?? role.rights.includes(right)
  const conflicts = all.conflicts.filter(c => c.rights.every(has) && c.rights.some(r => changes[r]))
  const groups = [...new Set(all.rights.map(r => r.group))]
  const send = (method: string, body?: unknown) => work.run(async () => {
    onDone(await api<AllRights>(method, `roles/${role.key}`, body))
    tell(text.say('saved'))
  })
  return (
    <form className="stack" onSubmit={e => {
      e.preventDefault()
      void send('PUT', { rights: changes, reason })
    }}>
      <div className="cols">{groups.map(g => {
        const rights = all.rights.filter(r => r.group === g)
        return (
          <fieldset key={g} className="card rights"><legend>{text.language === 'ar' ? rights[0]!.group_ar : g}</legend>{rights.map(r => (
            <label key={r.key} className="check"><input type="checkbox" checked={has(r.key)} onChange={() => setChanges(has(r.key) === role.rights.includes(r.key) ? { ...changes, [r.key]: !has(r.key) } : Object.fromEntries(Object.entries(changes).filter(([k]) => k !== r.key)))} />
              <span>{text.label(r)}{role.changed.includes(r.key) && <span className="quiet"> ({text.say('changed_right')})</span>}</span></label>
          ))}</fieldset>
        )
      })}</div>
      <div className="card stack rights-save">
        {conflicts.length > 0 && <div className="banner warn" role="alert"><Icon name="warn" /><div>{conflicts.map(c => <p key={c.message} dir="auto">{text.language === 'ar' ? c.message_ar : c.message}</p>)}</div></div>}
        <Labelled label={text.say('reason')} required={conflicts.length > 0} error={work.error?.fields.reason && text.say('required')}>{tie => <input {...tie} value={reason} maxLength={500} dir="auto" onChange={e => setReason(e.target.value)} />}</Labelled>
        <Failure error={work.error} />
        <div className="row end wrap">
          {role.active ? <button type="button" className="btn" disabled={work.busy} onClick={() => void send('PUT', { rights: {}, active: false, reason })}>{text.say('deactivate')}</button>
            : <button type="button" className="btn" disabled={work.busy} onClick={() => void send('PUT', { rights: {}, active: true, reason })}>{text.say('activate')}</button>}
          {role.active && <button type="button" className="btn" disabled={work.busy} onClick={() => void send('DELETE')}><Icon name="trash" />{text.say('remove')}</button>}
          <button className="btn primary" disabled={work.busy || Object.keys(changes).length === 0}><Icon name="save" />{text.say('save')}</button>
        </div>
      </div>
    </form>
  )
}

export function SettingsPage() {
  const { text } = useApp()
  const all = useLoaded(() => api<Setting[]>('GET', 'settings'), 'settings')
  return (
    <>
      <Head title={text.say('settings')} crumbs={[['/', text.say('home')], ['', text.say('administration')]]} />
      <Loaded of={all}>{list => <div className="cols">{list.map(s => <SettingCard key={`${s.name} ${s.value} ${s.wanted}`} setting={s} onDone={all.set} />)}</div>}</Loaded>
    </>
  )
}

function SettingCard({ setting: s, onDone }: { setting: Setting; onDone: (all: Setting[]) => void }) {
  const { meta, text, tell } = useApp()
  const work = useWork()
  const send = (method: string, path: string, body: unknown) => work.run(async () => {
    onDone(await api<Setting[]>(method, path, body))
    tell(text.say('saved'))
  })
  return (
    <section className="card stack"><h2>{text.label(s)}</h2>
      {(s.help || s.second_person) && <p className="quiet">{[text.language === 'ar' ? s.help_ar : s.help, s.second_person ? text.say('needs_second') : ''].filter(Boolean).join(' ')}</p>}
      <form className="stack" onSubmit={e => {
        e.preventDefault()
        const data = new FormData(e.currentTarget)
        void send('PUT', `settings/${s.name}`, { value: Number(data.get('value')), source: data.get('source') ?? '' })
      }}>
        <Labelled label={text.say('value')} required help={text.say('range', { n: s.minimum, m: s.maximum })} error={work.error?.fields.value && text.say('setting')}>{tie => <input {...tie} name="value" type="number" min={s.minimum} max={s.maximum} step={1} readOnly={!s.can_change} defaultValue={s.value} />}</Labelled>
        {s.second_person && <Labelled label={text.say('source')} required error={work.error?.fields.source && text.say('setting_source')}>{tie => <input {...tie} name="source" maxLength={400} dir="auto" readOnly={!s.can_change} defaultValue={s.source} />}</Labelled>}
        {!Object.keys(work.error?.fields ?? {}).length && <Failure error={work.error} />}
        {s.can_change && <button className="btn" disabled={work.busy}><Icon name="save" />{text.say('save')}</button>}
      </form>
      {s.wanted !== null && <div className="banner warn"><Icon name="clock" /><div><p>{text.say('waits_second', { n: s.wanted, m: s.wanted_by })}</p><p className="quiet" dir="auto">{s.wanted_source}</p>
        <div className="row">{s.can_confirm && <button className="btn small primary" disabled={work.busy || s.wanted_by === meta.person.username} onClick={() => void send('POST', `settings/${s.name}/decide`, { yes: true })}>{text.say('confirm')}</button>}
          {(s.can_change || s.can_confirm) && <button className="btn small" disabled={work.busy} onClick={() => void send('POST', `settings/${s.name}/decide`, { yes: false })}>{text.say('refuse')}</button>}</div></div></div>}
    </section>
  )
}
