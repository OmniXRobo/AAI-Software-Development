import { useEffect, useMemo, useRef, useState } from 'react'
import { api } from './api'
import { LAND } from './land'
import { Empty, Head, Icon, Link, Loaded, State, useLoaded } from './parts'
import { useApp } from './text'

interface Station { id: number; title: string; latitude: number | null; longitude: number | null }
interface Leg { id: number; order: number; from: number; to: number; state: string; planned: string | null; departed: string | null; arrived: string | null; stops: { station: number; kind: string | null }[] }
interface Trip { id: number; title: string; state: string; legs: Leg[]; position: { station: number; leg: number; at: string; moving: boolean } | null }
interface Places { stations: Station[]; trips: Trip[] }
interface Spot { x: number; y: number }

const [WIDTH, HEIGHT] = [900, 520]
/** A place in the projection of common web maps, as a part of the world. */
const spot = (longitude: number, latitude: number): Spot => ({ x: (longitude + 180) / 360, y: (1 - Math.asinh(Math.tan((latitude * Math.PI) / 180)) / Math.PI) / 2 })
const LAND_SPOTS = Object.entries(LAND).map(([name, rings]) => ({ name, rings: rings.map(r => Array.from({ length: r.length / 2 }, (_, i) => spot(r[i * 2]!, r[i * 2 + 1]!))) }))
const NAMES: [string, string, number, number][] = [['United Arab Emirates', 'الإمارات العربية المتحدة', 54.3, 23.55], ['Oman', 'عُمان', 56.3, 23.2], ['Saudi Arabia', 'السعودية', 51.3, 22.5], ['Arabian Gulf', 'الخليج العربي', 53.3, 25.4], ['Gulf of Oman', 'خليج عُمان', 57.1, 25.0]]

const isLate = (l: Leg) => !l.departed && l.planned !== null && Date.parse(`${l.planned}Z`) < Date.now()

/** The trips on a map that comes with the application. It shows where a station last recorded a trip, and says so; nobody follows a vehicle by satellite here. */
export function Plan({ trip }: { trip?: number }) {
  const { text } = useApp()
  const places = useLoaded(() => api<Places>('GET', trip ? `map/${trip}` : 'map'), String(trip ?? 'all'))
  const again = useRef(places.again)
  again.current = places.again
  useEffect(() => {
    if (trip) return
    const timer = setInterval(() => void again.current(), 30000)
    return () => clearInterval(timer)
  }, [trip])
  return <Loaded of={places}>{p => (p.trips.length === 0 ? <Empty icon="map">{text.say('map_empty')}</Empty> : <Drawing places={p} single={Boolean(trip)} />)}</Loaded>
}

function Drawing({ places: p, single }: { places: Places; single: boolean }) {
  const { meta, text } = useApp()
  const m = meta.map!
  const at = useMemo(() => new Map(p.stations.filter(s => s.latitude !== null && s.longitude !== null).map(s => [s.id, { ...spot(s.longitude!, s.latitude!), title: s.title }])), [p])
  const home = useMemo(() => {
    const all = [...at.values()]
    const [xs, ys] = [all.map(s => s.x), all.map(s => s.y)]
    const [x0, x1, y0, y1] = all.length ? [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)] : [spot(51.4, 0).x, spot(56.6, 0).x, spot(0, 26.2).y, spot(0, 22.6).y]
    const scale = Math.min((WIDTH * 0.7) / Math.max(x1 - x0, 0.0012), (HEIGHT * 0.66) / Math.max(y1 - y0, 0.0012))
    return { x: (x0 + x1) / 2, y: (y0 + y1) / 2, scale }
  }, [at])
  const [view, setView] = useState(home)
  useEffect(() => setView(home), [home])
  const [chosen, setChosen] = useState<number | null>(single ? p.trips[0]!.id : null)
  const drag = useRef<{ x: number; y: number; view: typeof view } | null>(null)
  const box = useRef<SVGSVGElement>(null)
  const put = (s: Spot) => ({ x: (s.x - view.x) * view.scale + WIDTH / 2, y: (s.y - view.y) * view.scale + HEIGHT / 2 })
  const zoom = (by: number) => setView(v => ({ ...v, scale: Math.min(2 ** 26, Math.max(2 ** 15, v.scale * by)) }))
  const line = (of: Spot[]) => of.map(put).map(q => `${q.x.toFixed(1)},${q.y.toFixed(1)}`).join(' ')
  const shown = chosen ? p.trips.filter(t => t.id === chosen) : p.trips
  const used = new Set(shown.flatMap(t => t.legs.flatMap(l => [l.from, l.to, ...l.stops.map(s => s.station)])))
  const e = meta.entities[m.legs]
  const nameOf = (id: number) => p.stations.find(s => s.id === id)?.title ?? ''
  const unplaced = p.stations.filter(s => used.has(s.id) && !at.has(s.id))
  return (
    <div className="stack">
      <figure className="map">
        <svg ref={box} viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={text.say('map_about', { n: shown.length })}
          onPointerDown={x => {
            drag.current = { x: x.clientX, y: x.clientY, view }
            x.currentTarget.setPointerCapture(x.pointerId)
          }} onPointerMove={x => {
            const d = drag.current
            if (!d) return
            const part = WIDTH / (box.current?.clientWidth || WIDTH)
            setView({ ...d.view, x: d.view.x - ((x.clientX - d.x) * part) / d.view.scale, y: d.view.y - ((x.clientY - d.y) * part) / d.view.scale })
          }} onPointerUp={() => { drag.current = null }} onPointerCancel={() => { drag.current = null }}>
          <rect className="sea" width={WIDTH} height={HEIGHT} />
          {m.tiles ? <Tiles view={view} address={m.tiles} />
            : <>{LAND_SPOTS.map(c => c.rings.map((r, i) => <polygon key={`${c.name}${i}`} className={c.name === 'United Arab Emirates' ? 'land own' : 'land'} points={line(r)} />))}
              {NAMES.map(([en, ar, x, y]) => { const q = put(spot(x, y)); return <text key={en} className="region" x={q.x} y={q.y}>{text.language === 'ar' ? ar : en}</text> })}</>}
          {shown.map(t => t.legs.map(l => {
            const way = [l.from, ...l.stops.map(s => s.station), l.to].map(n => at.get(n)).filter((s): s is Spot & { title: string } => Boolean(s))
            return way.length > 1 && <polyline key={l.id} className={`leg ${l.arrived ? 'done' : l.departed ? 'moving' : isLate(l) ? 'late' : ''}`} points={line(way)}><title>{`${t.title}: ${nameOf(l.from)} – ${nameOf(l.to)}`}</title></polyline>
          }))}
          {[...at].filter(([id]) => used.has(id)).map(([id, s]) => {
            const q = put(s)
            const end = shown.some(t => t.legs.some(l => l.from === id || l.to === id))
            return <g key={id} className={end ? 'station' : 'station stop'}><circle cx={q.x} cy={q.y} r={end ? 6 : 4} /><text x={q.x} y={q.y - 11}>{s.title}</text></g>
          })}
          {shown.map(t => {
            const s = t.position && at.get(t.position.station)
            if (!s) return null
            const q = put(s)
            return <g key={`p${t.id}`} className="here"><circle cx={q.x} cy={q.y} r="12" /><circle className="core" cx={q.x} cy={q.y} r="5" /><text x={q.x} y={q.y + 26}>{t.title}</text></g>
          })}
        </svg>
        <div className="map-tools"><button type="button" className="btn icon small" aria-label={text.say('zoom_in')} onClick={() => zoom(1.5)}><Icon name="plus" /></button>
          <button type="button" className="btn icon small" aria-label={text.say('zoom_out')} onClick={() => zoom(1 / 1.5)}><span aria-hidden="true">−</span></button>
          <button type="button" className="btn icon small" aria-label={text.say('whole_map')} onClick={() => setView(home)}><Icon name="refresh" /></button></div>
        <figcaption><span className="key"><i className="leg-key" />{text.say('leg_planned')}</span><span className="key"><i className="leg-key late" />{text.say('leg_late')}</span><span className="key"><i className="leg-key moving" />{text.say('leg_moving')}</span><span className="key"><i className="leg-key done" />{text.say('leg_done')}</span><span className="key"><i className="here-key" />{text.say('last_place')}</span>
          <small>{text.say('no_satellite')} {m.tiles ? m.credit : text.say('map_source')}</small></figcaption>
      </figure>
      {unplaced.length > 0 && <p className="quiet">{text.say('no_place', { n: unplaced.map(s => s.title).join(', ') })}</p>}
      <ul className="list places">{p.trips.map(t => (
        <li key={t.id}><div><div className="row apart"><b><Link to={`/e/${m.entity}/${t.id}`}><bdi>{t.title}</bdi></Link></b><span className="row"><State entity={m.entity} state={t.state} />{!single && <button type="button" className="btn plain small" aria-pressed={chosen === t.id} onClick={() => setChosen(chosen === t.id ? null : t.id)}>{text.say(chosen === t.id ? 'show_all' : 'show_only')}</button>}</span></div>
          <small>{t.position ? text.say(t.position.moving ? 'left_at' : 'arrived_at', { n: nameOf(t.position.station), m: text.time(t.position.at) }) : text.say('no_position')}</small>
          <ol className="tight">{t.legs.map(l => <li key={l.id}><bdi>{nameOf(l.from)}</bdi> {text.language === 'ar' ? '←' : '→'} <bdi>{nameOf(l.to)}</bdi> {e?.workflow ? <State entity={m.legs} state={l.state} /> : null} {isLate(l) && <span className="chip warn">{text.say('leg_late')}</span>}
            {l.stops.length > 0 && <small> {text.say('stops_at', { n: l.stops.map(s => nameOf(s.station)).join(', ') })}</small>}</li>)}</ol></div></li>
      ))}</ul>
    </div>
  )
}

/** Pictures of a map service, when its address is set on the server. */
function Tiles({ view, address }: { view: { x: number; y: number; scale: number }; address: string }) {
  const z = Math.max(0, Math.min(18, Math.round(Math.log2(view.scale / 256))))
  const count = 2 ** z
  const size = view.scale / count
  const from = [view.x - WIDTH / 2 / view.scale, view.y - HEIGHT / 2 / view.scale].map(v => Math.floor(v * count))
  const to = [view.x + WIDTH / 2 / view.scale, view.y + HEIGHT / 2 / view.scale].map(v => Math.floor(v * count))
  const all: [number, number][] = []
  for (let x = from[0]!; x <= to[0]!; x++) for (let y = Math.max(0, from[1]!); y <= Math.min(count - 1, to[1]!); y++) all.push([x, y])
  return <>{all.map(([x, y]) => <image key={`${z}/${x}/${y}`} href={address.replace('{s}', 'a').replace('{z}', String(z)).replace('{x}', String(((x % count) + count) % count)).replace('{y}', String(y))}
    x={(x / count - view.x) * view.scale + WIDTH / 2} y={(y / count - view.y) * view.scale + HEIGHT / 2} width={size + 0.5} height={size + 0.5} />)}</>
}

export function MapPage() {
  const { meta, text } = useApp()
  return <><Head title={text.label(meta.map!)} crumbs={[['/', text.say('home')]]} note={text.say('map_note')} /><section className="card"><Plan /></section></>
}
