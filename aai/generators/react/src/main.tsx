import { StrictMode, useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { AccountPage, AuditPage, PasswordForm, PeoplePage } from './admin'
import { api, onExpired, Refusal } from './api'
import { pages } from './custom'
import { ListPage } from './grid'
import { HomePage, NotesPage, ReportPage, type Note } from './home'
import { Failure, Labelled, Link, useWork } from './parts'
import { NewPage, RecordPage } from './record'
import { useRoute } from './route'
import { Context, Text, useApp, type Shared } from './text'
import type { Language, Meta } from './types'
import './style.css'

const NAME = document.title

function remembered(key: string): string {
  try {
    return localStorage.getItem(key) ?? ''
  } catch {
    return '' // the browser forbids it; then the choice holds until the page is closed
  }
}

function remember(key: string, value: string) {
  try {
    localStorage.setItem(key, value)
  } catch { /* see above */ }
}

export function App() {
  const [language, setLanguage] = useState<Language>(remembered('language') === 'ar' ? 'ar' : 'en')
  const [theme, setTheme] = useState(remembered('theme'))
  const [meta, setMeta] = useState<Meta | null | undefined>(undefined) // undefined: not known yet, null: not signed in
  const [failed, setFailed] = useState<Refusal | null>(null)
  const [message, setMessage] = useState('')
  const reload = useCallback(async () => {
    setFailed(null)
    try {
      const got = await api<Meta>('GET', 'meta')
      if (!remembered('language') || !got.languages.includes(language)) setLanguage(got.languages[0] ?? 'en')
      setMeta(got)
    } catch (e) {
      if (!(e instanceof Refusal)) throw e
      if (e.status === 401) setMeta(null)
      else setFailed(e)
    }
  }, [language])
  useEffect(() => {
    onExpired(() => setMeta(null))
    void reload()
  }, []) // once, at the start
  useEffect(() => {
    document.documentElement.lang = language
    document.documentElement.dir = language === 'ar' ? 'rtl' : 'ltr'
    if (meta) document.title = language === 'ar' ? meta.name_ar : meta.name
  }, [language, meta])
  useEffect(() => {
    if (theme) document.documentElement.dataset.theme = theme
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
      {(meta?.languages ?? ['en', 'ar']).length > 1 && <button className="plain" lang={language === 'ar' ? 'en' : 'ar'} onClick={() => {
        const next = language === 'ar' ? 'en' : 'ar'
        remember('language', next)
        setLanguage(next)
      }}>{language === 'ar' ? 'English' : 'العربية'}</button>}
      <button className="plain" aria-label={text.say('theme')} title={text.say('theme')} onClick={() => {
        const dark = theme ? theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches
        remember('theme', dark ? 'light' : 'dark')
        setTheme(dark ? 'light' : 'dark')
      }}>◐</button>
    </>
  )
  return (
    <Context.Provider value={shared}>
      {failed ? <main className="door"><div className="card" role="alert"><p>{text.refusal(failed)}</p><button onClick={() => void reload()}>{text.say('again')}</button></div></main>
        : meta === undefined ? <main className="door"><p role="status">{text.say('loading')}</p></main>
        : meta === null ? <SignIn switches={switches} />
        : meta.person.must_change ? <main className="door"><div className="card"><h1>{text.say('change_password')}</h1><p>{text.say('must_change')}</p><PasswordForm onDone={() => void reload()} /></div></main>
        : <Shell switches={switches} onSignOut={() => setMeta(null)} />}
      <div className="toast" role="status" aria-live="polite">{message && <span dir="auto">{message}</span>}</div>
    </Context.Provider>
  )
}

function SignIn({ switches }: { switches: ReactNode }) {
  const { text, reload } = useApp()
  const work = useWork()
  return (
    <main className="door">
      <form className="card" onSubmit={e => {
        e.preventDefault()
        const data = new FormData(e.currentTarget)
        void work.run(async () => {
          await api('POST', 'login', { username: data.get('username'), password: data.get('password') })
          await reload()
        })
      }}>
        <h1>{NAME}</h1>
        <Labelled label={text.say('username')} required>{tie => <input {...tie} name="username" autoComplete="username" autoCapitalize="none" autoFocus />}</Labelled>
        <Labelled label={text.say('password')} required>{tie => <input {...tie} name="password" type="password" autoComplete="current-password" />}</Labelled>
        <Failure error={work.error} />
        <button className="main" disabled={work.busy}>{text.say('sign_in')}</button>
        <div className="switches">{switches}</div>
      </form>
    </main>
  )
}

function Shell({ switches, onSignOut }: { switches: ReactNode; onSignOut: () => void }) {
  const { meta, text } = useApp()
  const at = useRoute()
  const [open, setOpen] = useState(false)
  const [notes, setNotes] = useState(0)
  const count = useCallback(() => void api<Note[]>('GET', 'notes').then(all => setNotes(all.filter(n => !n.seen).length), () => {}), [])
  useEffect(() => {
    setOpen(false)
    count()
    window.scrollTo?.(0, 0)
  }, [at.pathname, count])
  const line = (path: string, label: string) => {
    const here = at.pathname === path || (path !== '/' && at.pathname.startsWith(`${path}/`))
    return <li key={path}><Link to={path} aria-current={here ? 'page' : undefined}>{label}</Link></li>
  }
  return (
    <div className="shell">
      <a className="skip" href="#content">{text.say('skip')}</a>
      <header>
        <button className="plain burger" aria-expanded={open} aria-controls="menu" onClick={() => setOpen(!open)} aria-label={text.say('menu')}>☰</button>
        <Link to="/" className="brand">{text.language === 'ar' ? meta.name_ar : meta.name}</Link>
        <div className="switches">
          <Link to="/notes" aria-label={`${text.say('messages')}: ${notes}`}>{text.say('messages')}{notes > 0 && <b className="count">{notes}</b>}</Link>
          {switches}
          <Link to="/account"><span dir="auto">{meta.person.name}</span></Link>
          <button className="plain" onClick={() => void api('POST', 'logout').finally(onSignOut)}>{text.say('sign_out')}</button>
        </div>
      </header>
      <nav id="menu" className={open ? 'open' : ''} aria-label={text.say('menu')}>
        <ul>{line('/', text.say('home'))}{pages.map(p => line(p.path, text.label(p)))}</ul>
        {meta.modules.map(m => {
          const inside = m.entities.filter(n => meta.entities[n] && !meta.entities[n]!.screen.hidden)
          return inside.length > 0 && <div key={m.key}><h2>{text.label(m)}</h2><ul>{inside.map(n => line(`/e/${n}`, text.plural(meta.entities[n]!)))}</ul></div>
        })}
        {Object.keys(meta.reports).length > 0 && <div><h2>{text.say('reports')}</h2><ul>{Object.entries(meta.reports).map(([k, r]) => line(`/r/${k}`, text.label(r)))}</ul></div>}
        {meta.person.admin && <div><h2>{text.say('administration')}</h2><ul>{line('/people', text.say('people'))}{line('/audit', text.say('audit_all'))}</ul></div>}
      </nav>
      <main id="content" tabIndex={-1}><Where at={at} onSeen={count} /></main>
    </div>
  )
}

function Where({ at, onSeen }: { at: URL; onSeen: () => void }) {
  const { meta, text } = useApp()
  const own = pages.find(p => p.path === at.pathname)
  if (own) return <>{own.show()}</>
  const [, first = '', name = '', id = ''] = at.pathname.split('/').map(decodeURIComponent)
  const e = Object.hasOwn(meta.entities, name) ? meta.entities[name] : undefined
  if (first === '') return <HomePage />
  if (first === 'e' && e && id === '') return <ListPage entity={name} at={at} />
  if (first === 'e' && e?.can.create && id === 'new') return <NewPage key={at.href} entity={name} at={at} />
  if (first === 'e' && e && /^\d{1,18}$/.test(id)) return <RecordPage key={at.pathname} entity={name} id={Number(id)} />
  if (first === 'r' && Object.hasOwn(meta.reports, name)) return <ReportPage report={name} />
  if (first === 'notes') return <NotesPage onSeen={onSeen} />
  if (first === 'account') return <AccountPage />
  if (first === 'people' && meta.person.admin) return <PeoplePage />
  if (first === 'audit' && meta.person.admin) return <AuditPage />
  return <><h1>404</h1><p>{text.say('missing')}</p></>
}

const root = document.getElementById('root')
if (root) createRoot(root).render(<StrictMode><App /></StrictMode>)
