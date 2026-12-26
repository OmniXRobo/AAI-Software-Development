import './main' // draws the application; it asks its first question after this file has run
import { server, type Definition } from './server'

const { app, role, language } = (window as unknown as { PREVIEW: { app: Definition; role: string; language: string } }).PREVIEW
const answer = server(app, role, language)
window.fetch = ((path: string, init?: RequestInit) => answer(path, init)) as typeof fetch
// Downloads need the real server.
document.addEventListener('click', e => {
  if (e.target instanceof Element && e.target.closest('a[href^="/api/"]')) e.preventDefault()
}, true)
