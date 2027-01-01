import { StrictMode, useCallback, useEffect, useId, useLayoutEffect, useMemo, useState, useSyncExternalStore, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { HelpPage } from './help'
import { HelpKeys, LibraryPage, topicOf } from './library'
import { AccountPage, AuditPage, DefectsPage, PasswordForm, PeoplePage, RolesPage, SettingsPage } from './admin'
import { api, onExpired, onRights, query, Refusal } from './api'
import { ActionsPage, assistantName, AssistantPage, Floating } from './assistant'
import { ComposePage } from './compose'
import { pages } from './custom'
import { DeskPage } from './desk'
import { ListPage, START, writeAsk } from './grid'
import { HomePage, NotesPage, ReportPage, type Note } from './home'
import { firstTheme, iconOf, isClosed, language as chosen, look, remember, setClosed, THEMES } from './look'
import { MapPage } from './map'
import { Bones, Failure, Icon, Labelled, Link, Menu, useWork } from './parts'
import { NewPage, RecordPage } from './record'
import { go, useRoute } from './route'
import { Context, Text, useApp, type Shared } from './text'
import type { Entity, Language, Meta, Theme } from './types'
import './fonts.css'
import './theme.css'
import './kit.css'
import './style.css'

const NAME = document.title

export function App() {
  const [language, setLanguage] = useState<Language>(chosen() || 'en')
  const [theme, setTheme] = useState<Theme>(firstTheme)
  const [meta, setMeta] = useState<Meta | null | undefined>(undefined) // undefined: not known yet, null: not signed in
  const [failed, setFailed] = useState<Refusal | null>(null)
  const [message, setMessage] = useState('')
  const reload = useCallback(async () => {
    setFailed(null)
    try {
      const got = await api<Meta>('GET', 'meta')
      if (!chosen() || !got.languages.includes(language)) setLanguage(got.languages[0] ?? 'en')
      setMeta(got)
    } catch (e) {
      if (!(e instanceof Refusal)) throw e
      if (e.status === 401) setMeta(null)
      else setFailed(e)
    }
  }, [language])
  useEffect(() => {
    onExpired(() => setMeta(null))
    onRights(() => void reload())
    void reload()
  }, []) // once, at the start
  useLayoutEffect(() => { // before the pages ask for their data in this language
    document.documentElement.lang = language
    document.documentElement.dir = language === 'ar' ? 'rtl' : 'ltr'
    if (meta) document.title = language === 'ar' ? meta.name_ar : meta.name
  }, [language, meta])
  useEffect(() => {
    document.documentElement.dataset.theme = theme
  }, [theme])
  useEffect(() => {
    if (!message) return
    const wait = setTimeout(() => setMessage(''), 6000)
    return () => clearTimeout(wait)
  }, [message])
  const text = useMemo(() => new Text(language, meta?.currency ?? 'AED', meta?.timezone ?? 'UTC'), [language, meta])
  const shared = useMemo<Shared>(() => ({ meta: meta as Meta, text, reload, tell: setMessage }), [meta, text, reload])
  const switches = (
    <>
      {(meta?.languages ?? ['en', 'ar']).length > 1 && <button type="button" className="btn plain" lang={language === 'ar' ? 'en' : 'ar'} onClick={() => {
        const next = language === 'ar' ? 'en' : 'ar'
        remember('language', next)
        setLanguage(next)
      }}><Icon name="language" />{language === 'ar' ? 'English' : 'العربية'}</button>}
      <Menu look="btn plain icon" wide={false} name={text.say('theme')} label={<Icon name="theme" />}>
        {THEMES.map(t => (
          <button key={t} type="button" className="item" aria-pressed={t === theme} onClick={() => {
            remember('theme', t)
            setTheme(t)
          }}><span className={`swatch ${t}`} aria-hidden="true" />{text.say(t)}</button>
        ))}
      </Menu>
    </>
  )
  return (
    <Context.Provider value={shared}>
      {failed ? <Alone><p role="alert">{text.refusal(failed)}</p><button className="btn" onClick={() => void reload()}><Icon name="refresh" />{text.say('again')}</button></Alone>
        : meta === undefined ? <Alone><p role="status" className="sr">{text.say('loading')}</p><Bones /></Alone>
        : meta === null ? <SignIn switches={switches} />
        : meta.person.must_change ? <Alone><h1>{text.say('change_password')}</h1><p>{text.say('must_change')}</p><PasswordForm onDone={() => void reload()} /></Alone>
        : <Shell switches={switches} onSignOut={() => setMeta(null)} />}
      <div className="toasts" role="status" aria-live="polite">{message && <div className="toast"><Icon name="done" /><span dir="auto">{message}</span></div>}</div>
    </Context.Provider>
  )
}

function Alone({ children }: { children: ReactNode }) {
  return <main className="alone"><div className="card stack">{children}</div></main>
}

function SignIn({ switches }: { switches: ReactNode }) {
  const { text, reload } = useApp()
  const work = useWork()
  const [visible, setVisible] = useState(false)
  return (
    <main className="door">
      <div className="scene">
        <svg viewBox="0 0 600 700" preserveAspectRatio="xMidYMid slice" aria-hidden="true">{[90, 170, 260, 360, 470, 590].map(r => <circle key={r} cx="520" cy="640" r={r} />)}</svg>
        <span className="brand"><span className="mark"><Icon name={look.icon} /></span></span>
        <div><h1 dir="auto">{text.language === 'ar' ? look.name_ar : NAME}</h1><p>{text.say('sign_in_note')}</p></div>
      </div>
      <div className="entry">
        <div className="row corner">{switches}</div>
        <form onSubmit={e => {
          e.preventDefault()
          const data = new FormData(e.currentTarget)
          void work.run(async () => {
            await api('POST', 'login', { username: data.get('username'), password: data.get('password') })
            await reload()
          })
        }}>
          <h2>{text.say('sign_in')}</h2>
          <Labelled label={text.say('username')} required>{tie => <span className="with"><Icon name="user" /><input {...tie} name="username" autoComplete="username" autoCapitalize="none" autoFocus /></span>}</Labelled>
          <Labelled label={text.say('password')} required>{tie => <span className="with"><Icon name="lock" /><input {...tie} name="password" type={visible ? 'text' : 'password'} autoComplete="current-password" /></span>}</Labelled>
          <label className="check"><input type="checkbox" checked={visible} onChange={() => setVisible(!visible)} />{text.say('show_typed')}</label>
          <Failure error={work.error} />
          <button className="btn primary" aria-busy={work.busy} disabled={work.busy}>{text.say('sign_in')}</button>
        </form>
      </div>
    </main>
  )
}

const WIDE = '(min-width: 62.01rem)'
const watchWidth = (tell: () => void) => {
  const width = window.matchMedia?.(WIDE)
  width?.addEventListener('change', tell)
  return () => width?.removeEventListener('change', tell)
}
const useWide = () => useSyncExternalStore(watchWidth, () => window.matchMedia?.(WIDE).matches ?? true)

interface Entry { path: string; label: string; icon: string }
interface Part { key: string; label: string; icon: string; entries: Entry[] }

/** Every page this person may open, in groups. The menu and the search show the same ones. */
function useParts(): Part[] {
  const { meta, text } = useApp()
  const groups = [...new Set((meta.desks ?? []).map(d => d.group))]
  const parts: Part[] = [
    { key: '', label: '', icon: '', entries: [{ path: '/', label: text.say('home'), icon: 'dashboard' }, ...Object.entries(meta.compose ?? {}).filter(([n]) => meta.entities[n]?.can.create).map(([n, c]) => ({ path: `/e/${n}/new`, label: text.language === 'ar' ? c.title_ar : c.title, icon: 'plus' })),
      ...(meta.map ? [{ path: '/map', label: text.label(meta.map), icon: 'map' }] : []), ...(meta.assistant?.use ? [{ path: '/assistant', label: assistantName(meta, text), icon: 'star' }] : []),
      ...(meta.library ? [{ path: '/manual', label: text.say('manual'), icon: 'file' }, { path: '/videos', label: text.say('videos'), icon: 'eye' }] : []), ...(meta.manual ? [{ path: '/help', label: text.say('help'), icon: 'info' }] : []), ...pages.map(p => ({ path: p.path, label: text.label(p), icon: iconOf(p.label) }))] },
    ...groups.map(g => {
      const own = meta.desks!.filter(d => d.group === g)
      return { key: `_desk_${g}`, label: (text.language === 'ar' ? own[0]!.group_ar : g) || text.say('work'), icon: iconOf(g || 'task'), entries: own.map(d => ({ path: `/desk/${d.key}`, label: text.label(d), icon: d.icon || iconOf(d.label) })) }
    }),
    { key: '_dashboards', label: text.say('dashboards'), icon: 'dashboard', entries: (meta.dashboards ?? []).map(d => ({ path: `/d/${d.key}`, label: text.label(d), icon: iconOf(d.label) })) },
    ...meta.modules.map(m => ({
      key: m.key, label: text.label(m), icon: iconOf(m.label),
      entries: m.entities.filter(n => meta.entities[n] && !meta.entities[n]!.screen.hidden).map(n => ({ path: `/e/${n}`, label: text.plural(meta.entities[n]!), icon: iconOf(n) })),
    })),
    // A single figure of the first page needs no page of its own in the menu.
    { key: '_reports', label: text.say('reports'), icon: 'report', entries: Object.entries(meta.reports).filter(([, r]) => !(r.dashboard && r.chart === 'figure')).filter(([k, r], i, list) => !list.some(([l, o], j) => l !== k && text.label(o) === text.label(r) && (o.dashboard ? !r.dashboard || j < i : !r.dashboard && j < i)) ).map(([k, r]) => ({ path: `/r/${k}`, label: text.label(r), icon: 'trend' })) },
    { key: '_admin', label: text.say('administration'), icon: 'shield', entries: [...(meta.person.admin ? [{ path: '/people', label: text.say('people'), icon: 'users' }] : []), ...(meta.rights ? [{ path: '/roles', label: text.say('role_rights'), icon: 'shield' }] : []), ...(meta.settings ? [{ path: '/settings', label: text.say('settings'), icon: 'settings' }] : []), ...(meta.defects?.see ? [{ path: '/defects', label: text.say('defects'), icon: 'error' }] : []), ...(meta.assistant?.see ? [{ path: '/assistant/actions', label: text.say('assistant_actions'), icon: 'star' }] : []), ...(meta.person.admin ? [{ path: '/audit', label: text.say('audit_all'), icon: 'history' }] : [])] },
  ]
  return parts.filter(p => p.entries.length > 0)
}

const IN_LINE = 5

function Shell({ switches, onSignOut }: { switches: ReactNode; onSignOut: () => void }) {
  const { meta, text } = useApp()
  const at = useRoute()
  const parts = useParts()
  const wide = useWide()
  const across = look.navigation === 'top' && wide
  // Across the top there is room for one line. What does not fit is behind "All pages".
  const inLine = across && parts.length > IN_LINE + 2 ? IN_LINE : parts.length
  const [open, setOpen] = useState(false)
  const [notes, setNotes] = useState(0)
  const count = useCallback(() => void api<Note[]>('GET', 'notes').then(all => setNotes(all.filter(n => !n.seen).length), () => {}), [])
  useEffect(() => {
    setOpen(false)
    count()
    window.scrollTo?.(0, 0)
  }, [at.pathname, count])
  useEffect(() => {
    if (!open) return
    const key = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('keydown', key)
    return () => document.removeEventListener('keydown', key)
  }, [open])
  useEffect(() => { // an error in the page is told once, without what was entered
    if (!meta.defects) return
    const told = new Set<string>()
    const tell = (message: string) => {
      if (!message || told.has(message) || told.size > 5) return
      told.add(message)
      void api('POST', 'defects', { kind: 'page', text: message, place: location.pathname }).catch(() => {})
    }
    const failed = (e: ErrorEvent) => tell(e.message)
    const refused = (e: PromiseRejectionEvent) => { if (!(e.reason instanceof Refusal)) tell(String(e.reason)) }
    window.addEventListener('error', failed)
    window.addEventListener('unhandledrejection', refused)
    return () => {
      window.removeEventListener('error', failed)
      window.removeEventListener('unhandledrejection', refused)
    }
  }, [meta.defects])
  // A page with an entry of its own, such as Create Trip, is not also the list above it.
  const own = parts.some(p => p.entries.some(e => e.path === at.pathname))
  const isHere = (path: string) => at.pathname === path || (!own && path !== '/' && at.pathname.startsWith(`${path}/`))
  const line = (e: Entry) => <li key={e.path}><Link to={e.path} aria-current={isHere(e.path) ? 'page' : undefined}><Icon name={e.icon} />{e.label}</Link></li>
  // A long menu begins with the work of this person; the other groups are one click away.
  const long = parts.reduce((n, p) => n + p.entries.length, 0) > 24
  const [name = '', under = ''] = (text.language === 'ar' ? meta.name_ar : meta.name).split(/ [-–] (.*)/s)
  return (
    <div className={`app${look.navigation === 'top' ? ' top' : ''}${open ? ' rail-open' : ''}`}>
      <a className="skip" href="#content">{text.say('skip')}</a>
      <div className="rail">
        <Link to="/" className="brand"><span className="mark"><Icon name={look.icon} /></span><span>{name}{under && <small>{under}</small>}</span></Link>
        <nav id="menu" aria-label={text.say('menu')}>
          {parts.slice(0, inLine).map(p => (p.key === '' ? <ul key="">{p.entries.map(line)}</ul>
            : across ? <Menu key={p.key} look="" wide={false} label={<><Icon name={p.icon} />{p.label}<Icon name="down" /></>}><ul>{p.entries.map(line)}</ul></Menu>
            : <details key={p.key} open={!isClosed(p.key, long && !p.key.startsWith('_desk')) || p.entries.some(e => isHere(e.path))} onToggle={e => setClosed(p.key, !e.currentTarget.open)}>
                <summary><Icon name={p.icon} />{p.label}<Icon name="down" /></summary><ul>{p.entries.map(line)}</ul>
              </details>))}
          {inLine < parts.length && <Menu look="" wide={false} label={<><Icon name="menu" />{text.say('all_pages')}<Icon name="down" /></>}>
            <div className="all">{parts.slice(inLine).map(p => <section key={p.key}><span className="part"><Icon name={p.icon} />{p.label}</span><ul aria-label={p.label}>{p.entries.map(line)}</ul></section>)}</div>
          </Menu>}
        </nav>
      </div>
      {open && <div className="veil" onClick={() => setOpen(false)} />}
      <div className="body">
        <header className="topbar">
          <button className="btn plain icon burger" aria-expanded={open} aria-controls="menu" onClick={() => setOpen(!open)} aria-label={text.say('menu')}><Icon name="menu" /></button>
          <Find parts={parts} />
          {switches}
          <Link to="/notes" className="btn plain icon" aria-label={`${text.say('messages')}: ${notes}`}><Icon name="bell" />{notes > 0 && <span className="dot" />}</Link>
          <Menu look="btn plain who" wide={false} label={<><span className="avatar" aria-hidden="true">{meta.person.name.split(/\s+/).map(w => w[0]).slice(0, 2).join('')}</span><span dir="auto">{meta.person.name}</span></>}>
            <Link to="/account" className="item"><Icon name="user" />{text.say('account')}</Link>
            <button className="item" onClick={() => void api('POST', 'logout').finally(onSignOut)}><Icon name="logout" turn />{text.say('sign_out')}</button>
          </Menu>
        </header>
        <main id="content" className="page" tabIndex={-1}><Where at={at} onSeen={count} /></main>
      </div>
      {meta.library && <HelpKeys topic={topicOf(at.pathname, Object.keys(meta.compose ?? {}))} />}
      {meta.assistant?.use && at.pathname !== '/assistant' && <Floating at={at} />}
    </div>
  )
}

/** Opens a page of the menu by its name, or searches the typed words in one of the tables. */
function Find({ parts }: { parts: Part[] }) {
  const { meta, text } = useApp()
  const list = useId()
  const [typed, setTyped] = useState('')
  const [at, setAt] = useState(0)
  const words = typed.trim().toLowerCase()
  const all = parts.flatMap(p => p.entries)
  const tables = Object.entries(meta.entities).filter(([, e]: [string, Entity]) => !e.screen.hidden).slice(0, 5)
  const found: Entry[] = words ? [
    ...all.filter(e => e.label.toLowerCase().includes(words)).slice(0, 5),
    ...tables.map(([n, e]) => ({ path: `/e/${n}${query({ table: writeAsk({ ...START, q: typed.trim() }) })}`, label: text.say('find_in', { n: typed.trim(), m: text.plural(e) }), icon: 'search' })),
  ] : []
  const open = found.length > 0
  const take = (e: Entry | undefined) => {
    if (!e) return
    setTyped('')
    go(e.path)
  }
  return (
    <div className="search choose">
      <span className="with"><Icon name="search" /><input className="input" role="combobox" aria-expanded={open} aria-controls={list} aria-autocomplete="list" aria-activedescendant={open ? `${list}-${at}` : undefined}
        aria-label={text.say('find')} placeholder={text.say('find')} autoComplete="off" dir="auto" value={typed} onBlur={() => setTyped('')} onChange={e => {
          setTyped(e.target.value)
          setAt(0)
        }} onKeyDown={e => {
          const step = { ArrowDown: 1, ArrowUp: -1 }[e.key]
          if (step && open) {
            e.preventDefault()
            setAt((at + step + found.length) % found.length)
          } else if (e.key === 'Enter') take(found[at])
          else if (e.key === 'Escape') setTyped('')
        }} /></span>
      <ul id={list} role="listbox" hidden={!open} aria-label={text.say('find')}>{found.map((e, i) => (
        <li key={e.path} id={`${list}-${i}`} role="option" aria-selected={i === at} onPointerDown={x => {
          x.preventDefault()
          take(e)
        }}><Icon name={e.icon} />{e.label}</li>
      ))}</ul>
    </div>
  )
}

function Where({ at, onSeen }: { at: URL; onSeen: () => void }) {
  const { meta, text } = useApp()
  const own = pages.find(p => p.path === at.pathname)
  if (own) return <>{own.show()}</>
  const [, first = '', name = '', id = '', more = ''] = at.pathname.split('/').map(decodeURIComponent)
  const e = Object.hasOwn(meta.entities, name) ? meta.entities[name] : undefined
  if (first === '') return <HomePage at={at} />
  if (first === 'd' && meta.dashboards?.some(d => d.key === name)) return <HomePage key={name} at={at} on={name} />
  const desk = first === 'desk' && meta.desks?.find(d => d.key === name)
  if (desk) return <DeskPage key={name} desk={desk} />
  if (first === 'map' && meta.map) return <MapPage />
  if (first === 'manual' && meta.library) return <LibraryPage key="manual" kind="manual" />
  if (first === 'videos' && meta.library) return <LibraryPage key="videos" kind="videos" />
  if (first === 'e' && e?.can.create && id === 'new' && meta.compose?.[name]) return <ComposePage key={at.href} entity={name} at={at} />
  if (first === 'e' && e && /^\d{1,18}$/.test(id) && more === 'edit' && meta.compose?.[name]) return <ComposePage key={at.pathname} entity={name} id={Number(id)} at={at} />
  if (first === 'e' && e && id === '') return <ListPage entity={name} at={at} />
  if (first === 'e' && e?.can.create && id === 'new') return <NewPage key={at.href} entity={name} at={at} />
  if (first === 'e' && e && /^\d{1,18}$/.test(id)) return <RecordPage key={at.pathname} entity={name} id={Number(id)} />
  if (first === 'r' && Object.hasOwn(meta.reports, name)) return <ReportPage key={name} report={name} at={at} />
  if (first === 'notes') return <NotesPage onSeen={onSeen} />
  if (first === 'help' && meta.manual) return <HelpPage key={name} part={name} />
  if (first === 'account') return <AccountPage />
  if (first === 'people' && meta.person.admin) return <PeoplePage />
  if (first === 'roles' && meta.rights) return <RolesPage />
  if (first === 'settings' && meta.settings) return <SettingsPage />
  if (first === 'assistant' && name === '' && meta.assistant?.use) return <AssistantPage />
  if (first === 'assistant' && name === 'actions' && meta.assistant?.see) return <ActionsPage />
  if (first === 'defects' && meta.defects?.see) return <DefectsPage />
  if (first === 'audit' && meta.person.admin) return <AuditPage />
  return <><h1>404</h1><p>{text.say('missing')}</p></>
}

const root = document.getElementById('root')
if (root) createRoot(root).render(<StrictMode><App /></StrictMode>)
