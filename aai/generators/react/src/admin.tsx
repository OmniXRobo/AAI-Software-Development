import { useState } from 'react'
import { api } from './api'
import { Dialog, Failure, Labelled, Loaded, useLoaded, useWork } from './parts'
import { localTime, useApp, utcTime, type Word } from './text'

interface User { id: number; username: string; name: string; active: boolean; admin: boolean; org: number | null; roles: { role: string; until: string | null; granted_by: string }[] }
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
      <h1>{text.say('people')}</h1>
      <Loaded of={units}>{all => (
        <>
          <section className="card"><div className="title"><h2>{text.say('users')}</h2><div className="bar"><button className="main" onClick={() => setUser('new')}>{text.say('add')}: {text.say('person_short')}</button></div></div>
            <Loaded of={users}>{list => (
              <div className="scroll" tabIndex={0} role="region" aria-label={text.say('users')}><table>
                <thead><tr>{(['username', 'name', 'unit', 'roles', 'active'] as Word[]).map(w => <th key={w} scope="col">{text.say(w)}</th>)}</tr></thead>
                <tbody>{list.map(u => (
                  <tr key={u.id}><td><button className="link" onClick={() => setUser(u)}>{u.username}</button></td><td dir="auto">{u.name}</td><td dir="auto">{named(all.find(x => x.id === u.org))}</td>
                    <td>{[...(u.admin ? [text.say('admin')] : []), ...u.roles.map(r => (meta.roles[r.role] ? text.label(meta.roles[r.role]!) : r.role) + (r.until ? ` (${text.say('until')} ${text.time(r.until)})` : ''))].join(', ')}</td>
                    <td>{text.say(u.active ? 'yes' : 'no')}</td></tr>
                ))}</tbody></table></div>
            )}</Loaded>
          </section>
          <section className="card"><div className="title"><h2>{text.say('units')}</h2><div className="bar"><button className="main" onClick={() => setUnit('new')}>{text.say('add')}: {text.say('unit')}</button></div></div>
            <div className="scroll" tabIndex={0} role="region" aria-label={text.say('units')}><table>
              <thead><tr>{(['code', 'name', 'kind', 'parent'] as Word[]).map(w => <th key={w} scope="col">{text.say(w)}</th>)}</tr></thead>
              <tbody>{all.map(u => (
                <tr key={u.id}><td><button className="link" onClick={() => setUnit(u)}>{u.code}</button></td><td dir="auto">{text.language === 'ar' && u.name_ar ? u.name_ar : u.name}</td><td>{text.maybe(u.kind)}</td><td dir="auto">{named(all.find(x => x.id === u.parent))}</td></tr>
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
  const work = useWork()
  const wrong = (n: string) => work.error?.fields[n] && text.wrong(work.error.fields[n])
  return (
    <Dialog title={user ? user.username : `${text.say('add')}: ${text.say('person_short')}`} onClose={() => onClose()}>
      <form onSubmit={e => {
        e.preventDefault()
        const data = new FormData(e.currentTarget)
        const body = {
          username: data.get('username'), name: data.get('name'), org: data.get('org') ? Number(data.get('org')) : null, active: data.has('active'), admin: data.has('admin'), password: data.get('password'),
          roles: Object.entries(roles).map(([role, until]) => ({ role, until: until ? utcTime(until, text.timezone) : null })),
        }
        void work.run(async () => onClose(await api<User[]>(user ? 'PUT' : 'POST', user ? `users/${user.id}` : 'users', body)))
      }}>
        {own && <p className="box warn">{text.say('own_account')}</p>}
        <fieldset disabled={own} className="fields c2 bare">
          {!user && <Labelled label={text.say('username')} required error={wrong('username')}>{tie => <input {...tie} name="username" autoComplete="off" pattern="[a-zA-Z0-9][a-zA-Z0-9._\-]+" maxLength={60} />}</Labelled>}
          <Labelled label={text.say('name')} required error={wrong('name')}>{tie => <input {...tie} name="name" dir="auto" maxLength={120} defaultValue={user?.name} />}</Labelled>
          <Labelled label={text.say('unit')} error={wrong('org')}>{tie => <select {...tie} name="org" defaultValue={user?.org ?? ''}><option value="">–</option>{units.map(u => <option key={u.id} value={u.id}>{named(u)}</option>)}</select>}</Labelled>
          <Labelled label={text.say('password')} required={!user} help={text.say(user ? 'password_optional' : 'password_help')} error={wrong('password')}>{tie => <input {...tie} name="password" type="password" autoComplete="new-password" />}</Labelled>
          <label className="check"><input type="checkbox" name="active" defaultChecked={user?.active ?? true} />{text.say('active')}</label>
          <label className="check"><input type="checkbox" name="admin" defaultChecked={user?.admin ?? false} />{text.say('admin')}</label>
          <fieldset className="wide"><legend>{text.say('roles')}</legend>{Object.entries(meta.roles).map(([k, r]) => (
            <div key={k} className="role"><label className="check"><input type="checkbox" checked={k in roles} onChange={() => setRoles(k in roles ? Object.fromEntries(Object.entries(roles).filter(([n]) => n !== k)) : { ...roles, [k]: '' })} />{text.label(r)}</label>
              {k in roles && <input type="datetime-local" aria-label={`${text.label(r)}: ${text.say('until')}`} value={roles[k]} onChange={e => setRoles({ ...roles, [k]: e.target.value })} />}</div>
          ))}</fieldset>
        </fieldset>
        <Failure error={work.error} />
        <div className="actions"><button className="main" disabled={own || work.busy}>{text.say('save')}</button><button type="button" onClick={() => onClose()}>{text.say('cancel')}</button></div>
      </form>
    </Dialog>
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
      <form onSubmit={e => {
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
        <div className="actions"><button className="main" disabled={work.busy}>{text.say('save')}</button><button type="button" onClick={() => onClose()}>{text.say('cancel')}</button></div>
      </form>
    </Dialog>
  )
}

interface Log { total: number; items: { id: number; at: string; username: string; entity: string; record_id: number | null; action: string }[] }

export function AuditPage() {
  const { meta, text } = useApp()
  const [page, setPage] = useState(1)
  const log = useLoaded(() => api<Log>('GET', `audit?page=${page}`), String(page))
  return (
    <>
      <h1>{text.say('audit_all')}</h1>
      <Loaded of={log}>{l => (
        <>
          <div className="scroll" tabIndex={0} role="region" aria-label={text.say('audit_all')}><table>
            <thead><tr>{(['time', 'username', 'action', 'record'] as Word[]).map(w => <th key={w} scope="col">{text.say(w)}</th>)}</tr></thead>
            <tbody>{l.items.map(a => <tr key={a.id}><td>{text.time(a.at)}</td><td>{a.username}</td><td>{text.maybe(a.action)}</td><td>{meta.entities[a.entity] ? text.label(meta.entities[a.entity]!) : a.entity} {a.record_id}</td></tr>)}</tbody>
          </table></div>
          <nav className="pages" aria-label={text.say('audit_all')}><span role="status">{text.say('total', { n: text.amount(l.total) })}</span>
            <button disabled={page === 1} onClick={() => setPage(page - 1)}>{text.say('previous')}</button><button disabled={page * 100 >= l.total} onClick={() => setPage(page + 1)}>{text.say('next')}</button></nav>
        </>
      )}</Loaded>
    </>
  )
}

export function PasswordForm({ onDone }: { onDone: () => void }) {
  const { text } = useApp()
  const work = useWork()
  return (
    <form onSubmit={e => {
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
      <button className="main" disabled={work.busy}>{text.say('change_password')}</button>
    </form>
  )
}

export function AccountPage() {
  const { meta, text, tell } = useApp()
  const work = useWork()
  return (
    <>
      <h1>{text.say('account')}: <span dir="auto">{meta.person.name}</span></h1>
      <section className="card narrow"><h2>{text.say('change_password')}</h2><PasswordForm onDone={() => tell(text.say('saved'))} /></section>
      <section className="card narrow"><h2>{text.say('substitute')}</h2><p>{text.say('substitute_help')}</p>
        <form onSubmit={e => {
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
          <button className="main" disabled={work.busy}>{text.say('save')}</button>
        </form>
      </section>
    </>
  )
}
