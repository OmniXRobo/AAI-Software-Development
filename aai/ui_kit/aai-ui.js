/* AAI UI kit: the behaviour of the components in aai-ui.css. Put it in <head> without "defer", so the theme and the language are
   set before the page is drawn. No page needs a script of its own for what is listed here; attributes in the HTML say it all:

   data-ar="..."  data-ar-label="..."  data-ar-placeholder="..."   the Arabic text, aria-label and placeholder of an element
   data-set-theme="light|dark|premium"   data-set-lang="en|ar"   buttons that change theme and language
   data-open="id"  data-close   open the <dialog id="id">, close the dialog around the button
   data-toast="Saved." data-toast-ar="تم الحفظ."   a short message after a click
   <figure class="chart" data-chart="line|column|bar|share"> with a <table> inside: the chart is drawn from the table
   <table data-table data-page-size="8">: th with data-sort sorts; [data-search="tableId"] and [data-filter="tableId" data-col="3"] filter
   <form data-check>: empty and wrong fields get their message below them, and nothing is sent */
(() => {
  'use strict'
  const root = document.documentElement
  const THEMES = ['light', 'dark', 'premium']
  const asked = new URLSearchParams(location.search)
  const WORDS = {
    must: ['This field is needed.', 'هذا الحقل مطلوب.'], wrong: ['This value is not valid.', 'القيمة غير صحيحة.'],
    low: ['At least {n}.', '{n} على الأقل.'], high: ['At most {n}.', '{n} كحد أقصى.'],
    shown: ['{a}–{b} of {n}', '{a}–{b} من {n}'], none: ['0 results', 'لا توجد نتائج'], chosen: ['{n} selected', 'تم تحديد {n}'],
    table: ['Show as a table', 'عرض كجدول'], chart: ['Show as a chart', 'عرض كرسم بياني'],
  }
  const arabic = () => root.lang === 'ar'
  const say = (word, values = {}) => WORDS[word][arabic() ? 1 : 0].replace(/\{(\w)\}/g, (_, k) => values[k])
  const all = (what, within = document) => [...within.querySelectorAll(what)]
  const make = (tag, props = {}, ...inside) => {
    const e = Object.assign(document.createElement(tag), props)
    e.append(...inside)
    return e
  }
  const shape = (tag, attributes, words) => {
    const e = document.createElementNS('http://www.w3.org/2000/svg', tag)
    for (const [k, v] of Object.entries(attributes)) e.setAttribute(k, v)
    if (words !== undefined) e.textContent = words
    return e
  }
  const number = (value, digits) => new Intl.NumberFormat('en', digits === undefined ? {} : { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value)
  const stored = key => { try { return localStorage.getItem(key) } catch { return null } }
  const store = (key, value) => { try { localStorage.setItem(key, value) } catch { /* the browser forbids it: the choice holds for this page */ } }

  // ---------- Theme and language ----------
  function setTheme(name) {
    root.dataset.theme = THEMES.includes(name) ? name : 'light'
    for (const b of all('[data-set-theme]')) b.setAttribute('aria-pressed', b.dataset.setTheme === root.dataset.theme)
  }
  function setLanguage(language) {
    const ar = language === 'ar'
    root.lang = ar ? 'ar' : 'en'
    root.dir = ar ? 'rtl' : 'ltr'
    for (const e of all('[data-ar]')) {
      e.dataset.en ??= e.textContent
      e.textContent = ar ? e.dataset.ar : e.dataset.en
    }
    for (const [mine, attribute] of [['arLabel', 'aria-label'], ['arPlaceholder', 'placeholder'], ['arTitle', 'title']]) {
      for (const e of all(`[data-${mine.replace(/[A-Z]/g, c => '-' + c.toLowerCase())}]`)) {
        const own = 'en' + mine.slice(2)
        e.dataset[own] ??= e.getAttribute(attribute) ?? ''
        e.setAttribute(attribute, ar ? e.dataset[mine] : e.dataset[own])
      }
    }
    for (const b of all('[data-set-lang]')) b.setAttribute('aria-pressed', b.dataset.setLang === root.lang)
    document.dispatchEvent(new Event('aai:language'))
  }
  setTheme(asked.get('theme') ?? stored('aai-theme') ?? root.dataset.theme ?? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'))
  const language = asked.get('lang') ?? stored('aai-lang') ?? root.lang
  root.lang = language === 'ar' ? 'ar' : 'en'
  root.dir = language === 'ar' ? 'rtl' : 'ltr'

  // ---------- Messages ----------
  function toast(message) {
    const box = document.querySelector('.toasts') ?? document.body.appendChild(make('div', { className: 'toasts', role: 'status' }))
    const one = make('div', { className: 'toast' }, make('i', { className: 'i i-done', ariaHidden: 'true' }), make('span', { textContent: message }))
    box.append(one)
    setTimeout(() => one.remove(), 5000)
  }

  // ---------- Tables ----------
  function table(t) {
    const body = t.tBodies[0], rows = [...body.rows], size = Number(t.dataset.pageSize) || rows.length
    const tools = what => all(`[data-${what}="${t.id}"]`)
    const [search] = tools('search'), filters = tools('filter'), [count] = tools('count'), [pages] = tools('pages'), [bulk] = tools('bulk'), [nothing] = tools('empty')
    let page = 0
    const text = (row, col) => row.cells[col].dataset.value ?? row.cells[col].textContent.trim()
    function show() {
      const q = (search?.value ?? '').trim().toLowerCase()
      const fits = [...body.rows].filter(r => r.textContent.toLowerCase().includes(q)
        && filters.every(f => !f.value || (r.cells[f.dataset.col].dataset.key ?? text(r, f.dataset.col)) === f.value))
      page = Math.max(0, Math.min(page, Math.ceil(fits.length / size) - 1))
      const seen = new Set(fits.slice(page * size, (page + 1) * size))
      for (const r of rows) r.hidden = !seen.has(r)
      if (count) count.textContent = fits.length ? say('shown', { a: page * size + 1, b: page * size + seen.size, n: fits.length }) : say('none')
      if (nothing) nothing.hidden = fits.length > 0
      const [back, next] = pages ? all('button', pages) : []
      if (back) back.disabled = page === 0
      if (next) next.disabled = (page + 1) * size >= fits.length
      const chosen = rows.filter(r => r.querySelector('td input[type=checkbox]')?.checked).length
      if (bulk) {
        bulk.hidden = chosen === 0
        bulk.querySelector('[data-chosen]').textContent = say('chosen', { n: chosen })
      }
    }
    for (const b of all('th [data-sort]', t)) {
      b.addEventListener('click', () => {
        const th = b.closest('th'), up = th.getAttribute('aria-sort') !== 'ascending', col = th.cellIndex
        for (const other of all('th[aria-sort]', t)) other.removeAttribute('aria-sort')
        th.setAttribute('aria-sort', up ? 'ascending' : 'descending')
        const sorted = [...rows].sort((a, z) => text(a, col).localeCompare(text(z, col), root.lang, { numeric: true }) * (up ? 1 : -1))
        body.append(...sorted)
        page = 0
        show()
      })
    }
    const whole = t.querySelector('thead input[type=checkbox]')
    t.addEventListener('change', e => {
      if (e.target === whole) for (const r of rows) if (!r.hidden) r.querySelector('td input[type=checkbox]').checked = whole.checked
      show()
    })
    for (const f of [search, ...filters]) f?.addEventListener('input', () => { page = 0; show() })
    if (pages) all('button', pages).forEach((b, i) => b.addEventListener('click', () => { page += i ? 1 : -1; show() }))
    const label = () => {
      const heads = [...t.tHead.rows[0].cells].map(c => c.textContent.trim())
      for (const r of rows) [...r.cells].forEach((c, i) => { c.dataset.label = heads[i] })
    }
    document.addEventListener('aai:language', () => { label(); show() })
    label()
    show()
  }

  // ---------- Forms ----------
  function form(f) {
    f.noValidate = true
    const check = input => {
      const box = input.closest('.field')
      if (!box) return true
      const v = input.validity
      const why = v.valid ? '' : v.valueMissing ? say('must') : v.rangeUnderflow ? say('low', { n: input.min }) : v.rangeOverflow ? say('high', { n: input.max }) : say('wrong')
      let note = box.querySelector('.wrong')
      if (why && !note) {
        note = box.appendChild(make('small', { className: 'wrong', id: `${input.id}-wrong` }))
        input.setAttribute('aria-describedby', [input.getAttribute('aria-describedby'), note.id].filter(Boolean).join(' '))
      }
      if (note) {
        note.replaceChildren(...(why ? [make('i', { className: 'i i-error', ariaHidden: 'true' }), why] : []))
        note.hidden = !why
      }
      if (why) input.setAttribute('aria-invalid', 'true')
      else input.removeAttribute('aria-invalid')
      return !why
    }
    const inputs = () => [...f.elements].filter(e => e.willValidate && e.id)
    f.addEventListener('submit', e => {
      const wrong = inputs().filter(i => !check(i))
      if (wrong.length) {
        e.preventDefault()
        e.stopImmediatePropagation()
        wrong[0].focus()
      } else if (f.dataset.toast) {
        e.preventDefault()
        toast(arabic() ? f.dataset.toastAr : f.dataset.toast)
      }
    })
    f.addEventListener('change', e => e.target.id && e.target.willValidate && check(e.target))
    document.addEventListener('aai:language', () => inputs().filter(i => i.hasAttribute('aria-invalid')).forEach(check))
  }

  // ---------- Charts ----------
  function chart(figure) {
    const t = figure.querySelector('table'), kind = figure.dataset.chart
    const place = make('div'), hold = make('div', { className: 'scroll' })
    const digits = figure.dataset.digits === undefined ? undefined : Number(figure.dataset.digits), unit = figure.dataset.unit ?? ''
    t.replaceWith(place, hold)
    hold.append(t)
    hold.hidden = true
    const turn = make('button', { type: 'button', className: 'btn plain small as-table' })
    turn.addEventListener('click', () => { hold.hidden = !hold.hidden; place.hidden = !hold.hidden; draw() })
    figure.append(turn)
    const color = i => `var(--c${i + 1})`
    const write = v => number(v, digits) + unit
    const tip = make('div', { className: 'tip', hidden: true })

    function draw() {
      turn.textContent = say(hold.hidden ? 'table' : 'chart')
      if (place.hidden) return
      const names = [...t.tHead.rows[0].cells].slice(1).map(c => c.textContent.trim())
      const lines = [...t.tBodies[0].rows].map(r => ({ name: r.cells[0].textContent.trim(), values: [...r.cells].slice(1).map(c => Number(c.dataset.value ?? c.textContent.replace(/[^\d.-]/g, ''))) }))
      const legend = () => names.length > 1 ? [make('div', { className: 'legend' }, ...names.map((n, i) => make('span', {}, swatch(i), n)))] : []
      if (kind === 'bar') {
        const most = Math.max(...lines.map(l => l.values[0]))
        place.replaceChildren(make('div', { className: 'bars' }, ...lines.flatMap(l => {
          const fill = make('i')
          fill.style.inlineSize = `${l.values[0] / most * 100}%`
          return [make('span', { textContent: l.name }), make('span', { className: 'track' }, fill), make('b', { textContent: write(l.values[0]) })]
        })))
        return
      }
      if (kind === 'share') {
        const total = lines.reduce((sum, l) => sum + l.values[0], 0)
        const parts = lines.map((l, i) => { const p = swatch(i); p.style.flex = l.values[0]; p.title = `${l.name}: ${write(l.values[0])}`; return p })
        place.replaceChildren(make('div', { className: 'share' }, ...parts), make('div', { className: 'key' }, ...lines.map((l, i) =>
          make('span', {}, swatch(i), l.name, make('b', { textContent: write(l.values[0]) }), make('small', { textContent: `${number(l.values[0] / total * 100, 0)}%` })))))
        return
      }
      const width = figure.clientWidth, height = 248, rtl = arabic()
      if (!width) return
      const values = lines.flatMap(l => l.values), least = figure.dataset.from === undefined ? 0 : Number(figure.dataset.from)
      const rough = (Math.max(...values) - least) / 4, power = 10 ** Math.floor(Math.log10(rough)), step = [1, 2, 2.5, 5, 10].map(x => x * power).find(x => x >= rough * .999)
      const top = least + step * Math.ceil((Math.max(...values) - least) / step - 1e-9)
      const side = 14 + 8 * Math.max(...[least, top].map(v => write(v).length)), room = width - side - 12
      const y = v => 14 + (height - 44) * (1 - (v - least) / (top - least))
      const x = i => { const at = side + room * (i + .5) / lines.length; return rtl ? width - at : at }
      const svg = shape('svg', { viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': figure.getAttribute('aria-label') ?? t.caption?.textContent ?? names.join(', ') })
      for (let v = least; v <= top + step / 2; v += step) {
        svg.append(shape('line', { class: 'grid', x1: rtl ? 12 : side, x2: rtl ? width - side : width - 12, y1: y(v), y2: y(v) }),
          shape('text', { x: rtl ? width - side + 8 : side - 8, y: y(v) + 4, direction: 'ltr', 'text-anchor': rtl ? 'start' : 'end' }, write(v)))
      }
      const every = Math.ceil(lines.length * 52 / room)
      lines.forEach((l, i) => i % every || svg.append(shape('text', { x: x(i), y: height - 8, 'text-anchor': 'middle' }, l.name)))
      const cross = shape('line', { class: 'cross', y1: 14, y2: height - 30, visibility: 'hidden' })
      svg.append(cross)
      names.forEach((_, s) => {
        if (kind === 'line') {
          svg.append(shape('polyline', { points: lines.map((l, i) => `${x(i)},${y(l.values[s])}`).join(' '), fill: 'none', style: `stroke:${color(s)}`, 'stroke-width': 2, 'stroke-linejoin': 'round', 'stroke-linecap': 'round' }))
          lines.forEach((l, i) => svg.append(shape('circle', { cx: x(i), cy: y(l.values[s]), r: 4.5, style: `fill:${color(s)};stroke:var(--card)`, 'stroke-width': 2 })))
        } else {
          const wide = Math.min(24, room / lines.length * .7 / names.length - 2)
          lines.forEach((l, i) => {
            const left = x(i) + ((rtl ? names.length - 1 - s : s) - names.length / 2) * (wide + 2) + 1, h = y(least) - y(l.values[s]), r = Math.min(4, h, wide / 2)
            svg.append(shape('path', { d: `M${left} ${y(least)}v${r - h}q0 ${-r} ${r} ${-r}h${wide - 2 * r}q${r} 0 ${r} ${r}v${h - r}z`, style: `fill:${color(s)}` }))
          })
        }
      })
      lines.forEach((l, i) => {
        const hit = shape('rect', { class: 'hit', x: x(i) - room / lines.length / 2, y: 0, width: room / lines.length, height })
        hit.addEventListener('pointerenter', () => {
          tip.replaceChildren(make('b', { textContent: l.name }), ...names.map((n, s) => make('span', {}, swatch(s), n, make('b', { textContent: write(l.values[s]) }))))
          tip.hidden = false
          tip.style.left = `${Math.max(0, Math.min(width - tip.offsetWidth, x(i) - tip.offsetWidth / 2))}px`
          tip.style.top = `${svg.getBoundingClientRect().top - place.getBoundingClientRect().top - tip.offsetHeight + 20}px`
          for (const k of ['x1', 'x2']) cross.setAttribute(k, x(i))
          cross.setAttribute('visibility', kind === 'line' ? 'visible' : 'hidden')
        })
        svg.append(hit)
      })
      svg.addEventListener('pointerleave', () => { tip.hidden = true; cross.setAttribute('visibility', 'hidden') })
      place.replaceChildren(...legend(), svg, tip)
      tip.hidden = true
    }
    function swatch(i) {
      const e = make('i')
      e.style.background = color(i)
      return e
    }
    place.style.position = 'relative'
    let seen = 0
    const watcher = new ResizeObserver(() => { if (figure.clientWidth !== seen) { seen = figure.clientWidth; draw() } })
    watcher.observe(figure)
    document.addEventListener('aai:language', draw)
  }

  // ---------- Everything that reacts to a click or a key ----------
  document.addEventListener('click', e => {
    const at = what => e.target.closest?.(what)
    let b
    if ((b = at('[data-set-theme]'))) { store('aai-theme', b.dataset.setTheme); setTheme(b.dataset.setTheme) }
    if ((b = at('[data-set-lang]'))) { store('aai-lang', b.dataset.setLang); setLanguage(b.dataset.setLang) }
    if ((b = at('[data-open]'))) document.getElementById(b.dataset.open)?.showModal()
    if ((b = at('[data-close]'))) b.closest('dialog')?.close()
    if ((b = at('[data-toast]')) && b.tagName !== 'FORM') toast(arabic() ? b.dataset.toastAr : b.dataset.toast)
    if ((b = at('.group [aria-pressed]'))) for (const o of all('[aria-pressed]', b.parentElement)) o.setAttribute('aria-pressed', o === b)
    if ((b = at('.burger'))) b.setAttribute('aria-expanded', document.body.classList.toggle('rail-open'))
    else if (!at('.rail')) {
      document.body.classList.remove('rail-open')
      document.querySelector('.burger')?.setAttribute('aria-expanded', 'false')
    }
    if ((b = at('[role=tab]'))) tab(b)
    if (e.target.tagName === 'DIALOG') {
      const r = e.target.getBoundingClientRect()
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) e.target.close()
    }
    for (const m of all('details.menu[open]')) if (!m.contains(e.target) || at('.menu .item')) m.open = false
  })
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      document.body.classList.remove('rail-open')
      for (const m of all('details.menu[open]')) { m.open = false; m.querySelector('summary').focus() }
    }
    const now = e.target.closest?.('[role=tab]')
    if (now && ['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(e.key)) {
      const tabs = all('[role=tab]', now.closest('[role=tablist]')), forward = (e.key === 'ArrowRight') !== arabic()
      const next = e.key === 'Home' ? tabs[0] : e.key === 'End' ? tabs.at(-1) : tabs[(tabs.indexOf(now) + (forward ? 1 : -1) + tabs.length) % tabs.length]
      e.preventDefault()
      tab(next)
      next.focus()
    }
  })
  function tab(chosen) {
    for (const t of all('[role=tab]', chosen.closest('[role=tablist]'))) {
      t.setAttribute('aria-selected', t === chosen)
      t.tabIndex = t === chosen ? 0 : -1
      const panel = document.getElementById(t.getAttribute('aria-controls'))
      if (panel) panel.hidden = t !== chosen
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    setTheme(root.dataset.theme)
    setLanguage(root.lang)
    all('table[data-table]').forEach(table)
    all('form[data-check]').forEach(form)
    all('figure[data-chart]').forEach(chart)
    for (const list of all('[role=tablist]')) tab(list.querySelector('[aria-selected=true]') ?? list.querySelector('[role=tab]'))
  })
  window.AAI = { setTheme, setLanguage, toast }
})()
