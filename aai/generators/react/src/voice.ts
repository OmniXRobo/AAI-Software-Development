import { useCallback, useEffect, useRef, useState } from 'react'
import { api, Refusal } from './api'
import { remember } from './look'
import { useApp } from './text'

// What browsers offer for listening. Chrome and Edge send the sound to a service of their maker; a service of your own goes before it (SPEECH_URL).
interface Heard { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }
interface Listener { lang: string; interimResults: boolean; continuous: boolean; start: () => void; stop: () => void; onresult: ((e: Heard) => void) | null; onerror: ((e: { error: string }) => void) | null; onend: (() => void) | null }
type Making = new () => Listener

const TAGS = { en: 'en-US', ar: 'ar-AE' }
const longest = 30000 // milliseconds of one recording

const listener = (): Making | undefined => (window as unknown as { SpeechRecognition?: Making }).SpeechRecognition ?? (window as unknown as { webkitSpeechRecognition?: Making }).webkitSpeechRecognition

const wanted = () => {
  try {
    return localStorage.getItem('aloud') === 'yes'
  } catch {
    return false
  }
}

/** Listening and reading aloud. Where neither the server nor the browser can do it, the note says so; nothing pretends to have heard something. */
export function useVoice(onHeard: (words: string) => void) {
  const { meta, text } = useApp()
  const [listening, setListening] = useState(false)
  const [note, setNote] = useState('')
  const [aloud, keepAloud] = useState(wanted)
  const stop = useRef<() => void>(() => {})
  const heard = useRef(onHeard)
  heard.current = onHeard
  const own = meta.assistant
  const sound = useRef<HTMLAudioElement | null>(null)
  const quiet = useCallback(() => {
    sound.current?.pause()
    window.speechSynthesis?.cancel()
  }, [])
  useEffect(() => () => {
    stop.current()
    quiet()
  }, [quiet])

  const say = (words: string) => {
    if (!aloud || !own?.voice || !words) return
    quiet()
    if (own.speaks) {
      void fetch('/api/assistant/speak', { method: 'POST', credentials: 'same-origin', headers: { 'X-Requested-With': 'app', 'Content-Type': 'application/json' }, body: JSON.stringify({ text: words.slice(0, 1500), language: text.language }) })
        .then(async answer => {
          if (!answer.ok) throw new Error('voice')
          sound.current = new Audio(URL.createObjectURL(await answer.blob()))
          await sound.current.play()
        }).catch(() => setNote(text.say('talk_no_sound')))
      return
    }
    const voices = window.speechSynthesis?.getVoices() ?? []
    const fits = voices.filter(v => v.lang.toLowerCase().startsWith(text.language))
    if (!window.speechSynthesis || (voices.length > 0 && !fits.length)) return setNote(text.say('talk_no_sound'))
    const spoken = new SpeechSynthesisUtterance(words)
    spoken.lang = TAGS[text.language]
    const voice = fits.find(v => /male|david|george|guy|daniel|hamed|maged|naayf/i.test(v.name) && !/female/i.test(v.name)) ?? fits[0]
    if (voice) spoken.voice = voice
    window.speechSynthesis.speak(spoken)
  }

  const record = async () => {
    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    } catch {
      return setNote(text.say('talk_denied'))
    }
    const recorder = new MediaRecorder(stream)
    const parts: Blob[] = []
    const end = setTimeout(() => recorder.stop(), longest)
    recorder.ondataavailable = e => parts.push(e.data)
    recorder.onstop = () => {
      clearTimeout(end)
      stream.getTracks().forEach(t => t.stop())
      setListening(false)
      setNote(text.say('assistant_works'))
      const reader = new FileReader()
      reader.onload = () => void api<{ text: string }>('POST', 'assistant/hear', { sound: String(reader.result).split(',')[1] ?? '', kind: recorder.mimeType, language: text.language })
        .then(got => {
          setNote(got.text ? '' : text.say('talk_unheard'))
          if (got.text) heard.current(got.text)
        }, e => setNote(e instanceof Refusal ? text.refusal(e) : text.say('talk_unheard')))
      reader.readAsDataURL(new Blob(parts, { type: recorder.mimeType }))
    }
    stop.current = () => recorder.state !== 'inactive' && recorder.stop()
    recorder.start()
    setListening(true)
    setNote(text.say('talk_listens'))
  }

  const toggle = () => {
    if (listening) return stop.current()
    quiet()
    if (own?.hears && navigator.mediaDevices && 'MediaRecorder' in window) return void record()
    const Making = listener()
    if (!Making) return setNote(text.say('talk_no_voice'))
    const ear = new Making()
    ear.lang = TAGS[text.language]
    ear.interimResults = true
    ear.continuous = false
    let words = ''
    let failed = ''
    ear.onresult = e => {
      const all = Array.from(e.results)
      words = all.filter(r => r.isFinal).map(r => r[0]!.transcript).join(' ')
      setNote(all.map(r => r[0]!.transcript).join(' '))
    }
    ear.onerror = e => { failed = e.error }
    ear.onend = () => {
      setListening(false)
      setNote(words ? '' : text.say(failed === 'not-allowed' || failed === 'service-not-allowed' ? 'talk_denied' : failed && failed !== 'no-speech' && failed !== 'aborted' ? 'talk_no_voice' : 'talk_unheard'))
      if (words) heard.current(words)
    }
    stop.current = () => ear.stop()
    ear.start()
    setListening(true)
    setNote(text.say('talk_listens'))
  }

  return {
    listening, note, aloud, toggle, say,
    setAloud: (on: boolean) => {
      remember('aloud', on ? 'yes' : '')
      keepAloud(on)
      if (!on) quiet()
    },
  }
}
