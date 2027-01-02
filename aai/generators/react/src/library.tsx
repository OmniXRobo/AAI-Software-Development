import { useEffect, useRef, useState } from 'react'
import { api } from './api'
import { Dialog, Head, Icon, Loaded, useLoaded } from './parts'
import { useApp } from './text'
import type { Language } from './types'

interface Chapter { at: number; title: string; title_ar: string }
interface Video { key: string; title: string; title_ar: string; about?: string; about_ar?: string; topics: string[]; files: Partial<Record<Language, { file: string; other?: string; subtitles?: string; seconds: number }>>; chapters: Partial<Record<Language, Chapter[]>>; poster?: string }
export interface Library { manuals: Partial<Record<Language, { file: string; pages: Record<string, number> }>>; videos: Video[] }

const at = (file: string) => `/api/library/${file}`
const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`

/** What a page is about, in the words of the library: desk:tower, compose:trip, dashboard:trips, entity:vehicle, or the page itself. */
export function topicOf(path: string, compose: string[]): string {
  const [, first = '', name = '', third = '', fourth = ''] = path.split('/')
  if (first === 'e') return (third === 'new' || fourth === 'edit') && compose.includes(name) ? `compose:${name}` : `entity:${name}`
  if (first === 'desk' || first === 'd' || first === 'r') return `${{ desk: 'desk', d: 'dashboard', r: 'reports' }[first]}:${name}`
  return first || 'home'
}

/** The page of the manual for a topic; without an own one the page of its kind, then the first. */
const pageOf = (pages: Record<string, number>, topic: string) => pages[topic] ?? pages[topic.split(':')[0]!] ?? 1

export function ManualView({ topic }: { topic: string }) {
  const { text } = useApp()
  const library = useLoaded(() => api<Library>('GET', 'library'), 'library')
  return <Loaded of={library}>{l => {
    const own = l.manuals[text.language] ?? l.manuals.en
    if (!own) return <p>{text.say('no_manual')}</p>
    const page = pageOf(own.pages, topic)
    return <div className="stack manual"><p className="row"><a className="btn" href={`${at(own.file)}#page=${page}`} target="_blank" rel="noreferrer"><Icon name="file" />{text.say('open_pdf', { n: page })}</a><a className="btn plain" href={at(own.file)} download><Icon name="download" />{text.say('download')}</a></p>
      <iframe key={`${own.file}${page}`} title={text.say('manual')} src={`${at(own.file)}#page=${page}`} /></div>
  }}</Loaded>
}

export function VideosView({ topic = '' }: { topic?: string }) {
  const { text } = useApp()
  const library = useLoaded(() => api<Library>('GET', 'library'), 'library')
  const [chosen, setChosen] = useState('')
  const [spoken, setSpoken] = useState<Language>(text.language)
  useEffect(() => setSpoken(text.language), [text.language])
  const player = useRef<HTMLVideoElement>(null)
  return <Loaded of={library}>{l => {
    const named = (v: { title: string; title_ar: string }) => (text.language === 'ar' ? v.title_ar : v.title)
    const now = l.videos.find(v => v.key === chosen) ?? l.videos.find(v => v.topics.includes(topic)) ?? l.videos.find(v => v.topics.includes(topic.split(':')[0]!)) ?? l.videos[0]
    if (!now) return <p>{text.say('no_videos')}</p>
    const own = now.files[spoken] ?? now.files.en
    return (
      <div className="videos">
        <div className="stack">
          <h2 dir="auto">{named(now)}</h2>
          {own && <video key={own.file} ref={player} controls preload="metadata" playsInline poster={now.poster && at(now.poster)}>{[own.file, own.other].map(f => f && <source key={f} src={at(f)} type={f.endsWith('.webm') ? 'video/webm' : 'video/mp4'} />)}{own.subtitles && <track default kind="subtitles" srcLang={spoken} label={spoken === 'ar' ? 'العربية' : 'English'} src={at(own.subtitles)} />}</video>}
          <div className="group one-of" role="group" aria-label={text.say('spoken')}>{(['en', 'ar'] as const).filter(x => now.files[x]).map(x => <button key={x} type="button" className="btn small" aria-pressed={x === spoken} lang={x} onClick={() => setSpoken(x)}>{x === 'ar' ? 'العربية' : 'English'}</button>)}</div>
          {(now.chapters[spoken] ?? []).length > 0 && <ol className="chapters">{now.chapters[spoken]!.map(c => <li key={c.at}><button type="button" className="link" onClick={() => {
            if (!player.current) return
            player.current.currentTime = c.at
            void player.current.play()
          }}><span className="num">{clock(c.at)}</span> {named(c)}</button></li>)}</ol>}
        </div>
        <ul className="cards-list">{l.videos.map((v, i) => <li key={v.key}><button type="button" aria-pressed={v.key === now.key} onClick={() => setChosen(v.key)}><b>{i + 1}. {named(v)}</b><span className="bits"><small>{clock((v.files[spoken] ?? v.files.en)?.seconds ?? 0)}</small></span></button></li>)}</ul>
      </div>
    )
  }}</Loaded>
}

/** F1 opens the manual at the page about this screen, F2 the videos. The page below stays as it is. */
export function HelpKeys({ topic }: { topic: string }) {
  const { text } = useApp()
  const [open, setOpen] = useState<'' | 'manual' | 'videos'>('')
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const wanted = ({ F1: 'manual', F2: 'videos' } as const)[e.key as 'F1' | 'F2']
      if (!wanted || e.ctrlKey || e.altKey || e.metaKey) return
      e.preventDefault()
      setOpen(now => (now === wanted ? '' : wanted))
    }
    document.addEventListener('keydown', key)
    return () => document.removeEventListener('keydown', key)
  }, [])
  return open && <Dialog wide title={text.say(open === 'manual' ? 'manual' : 'videos')} onClose={() => setOpen('')}>{open === 'manual' ? <ManualView topic={topic} /> : <VideosView topic={topic} />}</Dialog>
}

export function LibraryPage({ kind }: { kind: 'manual' | 'videos' }) {
  const { text } = useApp()
  return <><Head title={text.say(kind)} crumbs={[['/', text.say('home')]]} note={text.say(kind === 'manual' ? 'manual_note' : 'videos_note')} /><section className="card">{kind === 'manual' ? <ManualView topic="home" /> : <VideosView />}</section></>
}
