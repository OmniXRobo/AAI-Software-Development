import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { readAsk, START, writeAsk } from './grid'
import { dependents } from './inputs'
import { hiddenFields, holds, layouts } from './layout'
import { look } from './look'
import { App } from './main'
import { go } from './route'
import { localTime, Text, utcTime } from './text'
import type { Detail, Entity, Field, Meta } from './types'

const field = (type: Field['type'], label: string, more: Partial<Field> = {}): Field => ({
  type, label, label_ar: `ع ${label}`, help: '', help_ar: '', required: false, length: 0, min: null, max: null, precision: 0, scale: 0, values: [], default: null, to: '', cascade: false, filter_by: {},
  format: '', writable: true, ...more,
})
const place: Entity = {
  label: 'Shop', label_ar: 'متجر', plural: 'Shops', plural_ar: 'المتاجر', number: '', attachments: false, title: ['name'], children: [], can: { create: true, read: true, update: true, delete: true },
  fields: {
    name: field('text', 'Name', { required: true, length: 40 }), country: field('reference', 'Country', { to: 'country' }), city: field('reference', 'City', { to: 'city', filter_by: { country: 'country' } }),
    area: field('reference', 'Area', { to: 'area', filter_by: { city: 'city' } }), rent: field('decimal', 'Rent', { scale: 2, format: 'currency' }), secret: field('text', 'Worked out', { writable: false }),
  },
  screen: { columns: ['name', 'rent'], sections: [{ title: 'Shop', title_ar: 'متجر', columns: 2, fields: ['name', 'country', 'city', 'area', 'rent', 'secret'] }], sort: 'name', descending: false, hidden: false },
  workflow: null,
}
const meta: Meta = {
  name: 'Shop office', name_ar: 'إدارة المتاجر', languages: ['en', 'ar'], currency: 'AED', timezone: 'Asia/Dubai', roles: {}, reports: {},
  person: { id: 1, username: 'sara', name: 'Sara', admin: false, must_change: false, org: null, roles: ['owner'] },
  modules: [{ key: 'all', label: 'All', label_ar: 'الكل', entities: ['shop'] }], entities: { shop: place },
}
const record: Detail = {
  id: 7, version: 3, number: '', state: '', updated_at: '2026-01-05T08:00:00', updated_by: 'sara', reverses: null, values: { name: 'Corner', country: 1, city: 2, area: 3, rent: '1250.50', secret: 'x' },
  labels: { country: 'UAE', city: 'Dubai', area: 'Deira' }, can: { update: true, delete: true, actions: [], reverse: false }, pending: null, history: [],
}

type Answer = [number, unknown]
let answers: Record<string, Answer>
const sent: { address: string; body: unknown; headers: Record<string, string> }[] = []

beforeEach(() => {
  sent.length = 0
  delete layouts['shop']
  localStorage.clear()
  answers = { 'GET meta': [200, meta], 'GET notes': [200, []], 'GET dashboard': [200, { tasks: [], reports: [], notes: 0 }], 'GET views/shop': [200, []], 'GET records/shop/7': [200, record], 'GET records/shop/7/audit': [200, []] }
  vi.stubGlobal('fetch', async (path: string, init: RequestInit) => {
    const address = `${init.method} ${path.replace('/api/', '')}`
    sent.push({ address, body: init.body ? JSON.parse(String(init.body)) : undefined, headers: init.headers as Record<string, string> })
    const [status, body] = answers[address] ?? answers[address.split('?')[0]!] ?? [404, { error: { code: 'not_found', message: address } }]
    return new Response(JSON.stringify(body), { status })
  })
})
afterEach(() => {
  cleanup()
  go('/')
})

test('amounts keep every digit, and days and times are those of the time zone of the application', () => {
  const text = new Text('en', 'AED', 'Asia/Dubai')
  expect(text.show(field('decimal', 'x', { scale: 2 }), '12345678901234567.89')).toBe('12,345,678,901,234,567.89')
  expect(text.show(field('date', 'x'), '2026-12-31')).toBe('31 Dec 2026')
  const day = (years: number, days: number) => { const d = new Date(`${localTime(new Date().toISOString().slice(0, 19), 'Asia/Dubai').slice(0, 10)}T00:00:00Z`); d.setUTCFullYear(d.getUTCFullYear() + years); return new Date(d.getTime() + days * 86400000).toISOString().slice(0, 10) }
  for (const [d, words] of [[day(-37, 0), '(37 years)'], [day(-37, 1), '(36 years)']] as const) expect(text.show(field('date', 'x', { format: 'birthday' }), d)).toContain(words)
  for (const [d, words] of [[day(0, 0), '(0 days left)'], [day(0, 5), '(5 days left)'], [day(0, -1), '(ended)']] as const) expect(text.show(field('date', 'x', { format: 'expiry' }), d)).toContain(words)
  expect(text.show(field('integer', 'x', { format: 'duration' }), 300)).toBe('5 h 0 min')
  expect(text.daysOn('2027-01-20T18:00:00', '2027-01-20T23:00:00')).toBe(' (next day)')
  expect(text.time('2026-12-31T21:30:00')).toMatch(/1 Jan 2027.*01:30/)
  expect(localTime('2026-12-31T21:30:00', 'Asia/Dubai')).toBe('2027-01-01T01:30')
  for (const zone of ['Asia/Dubai', 'Europe/Berlin', 'America/New_York', 'UTC']) {
    for (const day of ['2026-01-15T12:00:00', '2026-03-29T03:30:00', '2026-07-01T23:59:00']) expect(utcTime(localTime(day, zone), zone)).toBe(day)
  }
  expect(new Text('ar', 'AED', 'Asia/Dubai').show(field('boolean', 'x'), true)).toBe('نعم')
})

test('a change empties everything that depends on it', () => {
  expect(dependents(place, 'country')).toEqual(['city', 'area'])
  expect(dependents(place, 'area')).toEqual([])
})

test('the address keeps the table, and a damaged address shows the table as it starts', () => {
  const ask = { ...START, q: 'x', page: 3, filter: [{ field: 'name', op: '=', value: 'a' }] }
  expect(readAsk(writeAsk(ask))).toEqual(ask)
  expect(writeAsk(START)).toBe('')
  expect(readAsk('{"filter":')).toEqual(START)
  expect(readAsk('{"filter":"x"}')).toEqual(START)
})

test('without a session the sign-in opens, and a wrong password says so', async () => {
  answers['GET meta'] = [401, { error: { code: 'session', message: '' } }]
  answers['POST login'] = [401, { error: { code: 'sign_in', message: 'no' } }]
  render(<App />)
  fireEvent.change(await screen.findByLabelText(/User name/), { target: { value: 'sara' } })
  fireEvent.change(screen.getByLabelText(/Password/), { target: { value: 'wrong' } })
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
  expect((await screen.findByRole('alert')).textContent).toContain('User name or password is wrong')
  expect(sent.at(-1)!.headers['X-Requested-With']).toBe('app')
})

test('Arabic turns the direction of the page', async () => {
  render(<App />)
  fireEvent.click(await screen.findByRole('button', { name: 'العربية' }))
  expect(document.documentElement.dir).toBe('rtl')
  expect(screen.getByRole('link', { name: 'المتاجر' })).toBeTruthy()
})

test('editing sends only what changed, and a refusal stands at its field', async () => {
  go('/e/shop/7')
  answers['PUT records/shop/7'] = [422, { error: { code: 'validation', message: '', fields: { rent: 'too_large' } } }]
  render(<App />)
  expect(await screen.findByText(/1,250\.50/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
  expect(screen.queryByLabelText('Worked out')).toBeNull()
  fireEvent.change(screen.getByLabelText('Rent'), { target: { value: '99' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save' }))
  await waitFor(() => expect(screen.getByLabelText('Rent').getAttribute('aria-invalid')).toBe('true'))
  expect(sent.find(s => s.address === 'PUT records/shop/7')!.body).toEqual({ version: 3, values: { rent: '99' } })
})

test('choices of the former country are not offered while the new ones are on their way', async () => {
  go('/e/shop/7')
  answers['GET options/shop/country'] = [200, [{ id: 9, label: 'Oman' }]]
  answers['GET options/shop/city'] = [200, [{ id: 2, label: 'Dubai' }]]
  render(<App />)
  fireEvent.click(await screen.findByRole('button', { name: 'Edit' }))
  const country = screen.getByLabelText('Country'), city = screen.getByLabelText('City')
  fireEvent.click(city)
  await screen.findByRole('option', { name: 'Dubai' })
  fireEvent.keyDown(city, { key: 'Escape' })
  fireEvent.click(country)
  await screen.findByRole('option', { name: 'Oman' })
  fireEvent.keyDown(country, { key: 'Enter' })
  answers['GET options/shop/city'] = [200, [{ id: 5, label: 'Muscat' }]]
  fireEvent.click(city)
  expect(screen.queryByRole('option', { name: 'Dubai', hidden: true })).toBeNull()
  await screen.findByRole('option', { name: 'Muscat' })
})

test('the list of a resource that is used once at a time asks with the values of the form', async () => {
  go('/e/shop/7')
  place.fields.country!.period = ['rent']
  answers['GET options/shop/country'] = [200, [{ id: 9, label: 'Oman' }]]
  render(<App />)
  fireEvent.click(await screen.findByRole('button', { name: 'Edit' }))
  fireEvent.click(screen.getByLabelText('Country'))
  await screen.findByRole('option', { name: 'Oman' })
  delete place.fields.country!.period
  const asked = sent.find(s => s.address.startsWith('GET options/shop/country'))!.address
  expect(JSON.parse(new URLSearchParams(asked.split('?')[1]).get('parents')!)).toEqual({ rent: '1250.50', id: 7 })
})

test('the limits of a person follow each other, and only what is left is saved', async () => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true } // jsdom has none
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.open = false }
  go('/people')
  const item = (id: number, label: string, above = {}) => ({ id, label, above })
  answers['GET meta'] = [200, { ...meta, limited: true, person: { ...meta.person, admin: true }, roles: { owner: { label: 'Owner', label_ar: 'مالك' } } }]
  answers['GET units'] = [200, []]
  answers['GET users'] = [200, [{ id: 2, username: 'omar', name: 'Omar', active: true, admin: false, org: null, roles: [], limits: { group: [1, 2], kind: [11, 21] } }]]
  answers['GET limits'] = [200, [
    { entity: 'group', plural: 'Groups', plural_ar: 'المجموعات', required: true, above: [], items: [item(1, 'Bus'), item(2, 'Van')] },
    { entity: 'kind', plural: 'Kinds', plural_ar: 'الأنواع', required: false, above: ['group'], items: [item(11, 'Big', { group: 1 }), item(21, 'Box', { group: 2 })] }]]
  answers['PUT users/2'] = [422, { error: { code: 'validation', message: 'x', fields: { 'limits.group': 'required' } } }]
  render(<App />)
  fireEvent.click(await screen.findByRole('button', { name: 'omar' }))
  fireEvent.click(await screen.findByRole('checkbox', { name: 'Van' }))
  expect(screen.queryByRole('checkbox', { name: 'Box' })).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Save' }))
  await waitFor(() => expect((sent.find(s => s.address === 'PUT users/2')!.body as { limits: unknown }).limits).toEqual({ group: [1], kind: [11] }))
  expect((await screen.findAllByRole('alert')).length).toBeGreaterThan(1)
})

test('a step asks for its fields, employee number and code, and a list report shows its conditions and files', async () => {
  HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true }
  HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.open = false }
  const words = { label: 'Release', label_ar: 'إطلاق' }
  const flow = { states: { open: { label: 'Open', label_ar: 'مفتوح', final: false, hours: 0 } }, transitions: { release: { ...words, comment: false, approvals: false, code: true, fields: ['name'], required: ['name'] } } }
  answers['GET meta'] = [200, { ...meta, exports: ['xlsx', 'pdf'], entities: { shop: { ...place, workflow: flow } },
    reports: { dear: { label: 'Dear shops', label_ar: 'متاجر', entity: 'shop', group_by: '', measure: 'count', field: '', chart: 'list', dashboard: false, columns: ['rent'], sort: 'rent', descending: true } } }]
  answers['GET records/shop/7'] = [200, { ...record, state: 'open', can: { ...record.can, actions: ['release'] } }]
  answers['POST records/shop/7/actions/release'] = [422, { error: { code: 'wrong_code', message: 'Employee number or code is wrong. Attempts left: 2.', fields: { code: 'invalid' } } }]
  go('/e/shop/7')
  render(<App />)
  fireEvent.click(await screen.findByRole('button', { name: 'Release' }))
  fireEvent.change(screen.getByLabelText(/Employee number/), { target: { value: 'E-2' } })
  fireEvent.change(screen.getByLabelText(/Authentication code/), { target: { value: '482913' } })
  expect((screen.getByLabelText(/Authentication code/) as HTMLInputElement).type).toBe('password')
  fireEvent.submit(screen.getByLabelText(/Employee number/).closest('form')!)
  await screen.findByText('Employee number or code is wrong. Attempts left: 2.')
  expect(sent.find(s => s.address === 'POST records/shop/7/actions/release')!.body).toEqual({ version: 3, comment: '', to: '', values: { name: 'Corner' }, employee_no: 'E-2', code: '482913' })
  answers['GET records/shop'] = [200, { items: [], total: 0, page: 1, size: 25 }]
  go('/r/dear')
  await screen.findByRole('heading', { name: 'Dear shops' })
  const asked = new URLSearchParams(sent.filter(s => s.address.startsWith('GET records/shop?')).at(-1)!.address.split('?')[1])
  expect([asked.get('behind'), asked.get('sort'), asked.get('dir')]).toEqual(['{"report":"dear","scope":{}}', 'rent', 'desc'])
  const file = new URL((await screen.findByText('PDF')).closest('a')!.href)
  expect([file.pathname, file.searchParams.get('columns'), file.searchParams.get('report'), file.searchParams.get('format')]).toEqual(['/api/records/shop/export', 'rent', 'dear', 'pdf'])
})

test('a dashboard filters its figures, opens the records behind a number and shows alerts at home', async () => {
  const report = { label: 'Shops', label_ar: 'المتاجر', entity: 'shop', group_by: '', measure: 'count', field: '', chart: 'figure', dashboard: true }
  answers['GET meta'] = [200, { ...meta, alerts: true, report_filters: ['shop'], dashboards: [{ key: 'day', label: 'Today', label_ar: 'اليوم' }], entities: { shop: place }, reports: { many: { ...report, on: 'day' } } }]
  answers['GET records/shop'] = [200, { items: [record], total: 1, page: 1, size: 200 }]
  answers['GET dashboard'] = [200, { tasks: [], notes: 0, reports: [{ key: 'many', left: ['from'], rows: [{ group: null, label: '', value: '7' }] }], alerts: [{ key: 'late', label: 'Late', label_ar: 'متأخر', entity: 'shop', id: 7, title: 'Corner', since: '2027-01-15T08:00:00' }] }]
  go('/')
  render(<App />)
  expect((await screen.findByRole('link', { name: /Late: Corner/ })).getAttribute('href')).toBe('/e/shop/7')
  fireEvent.click(await screen.findByRole('link', { name: 'Today' }))
  await screen.findByRole('heading', { name: 'Today' })
  expect(screen.queryByRole('link', { name: /Late: Corner/ })).toBeNull()
  await screen.findByText('Not filtered by From')
  fireEvent.change(await screen.findByLabelText('From'), { target: { value: '2027-01-15' } })
  await waitFor(() => expect(sent.some(s => s.address.startsWith('GET dashboard?on=day') && s.address.includes('2027-01-15'))).toBe(true))
  fireEvent.click(await screen.findByRole('link', { name: /Shops.*7/ }))
  await screen.findByText(/Report: Shops/)
  expect(new URLSearchParams(sent.filter(s => s.address.startsWith('GET records/shop?')).at(-1)!.address.split('?')[1]).get('behind')).toBe('{"report":"many","scope":{"from":"2027-01-15"}}')
})

test('another country empties city and area and says it', async () => {
  go('/e/shop/7')
  answers['GET options/shop/country'] = [200, [{ id: 9, label: 'Oman' }]]
  render(<App />)
  fireEvent.click(await screen.findByRole('button', { name: 'Edit' }))
  const country = screen.getByLabelText('Country')
  fireEvent.click(country)
  await screen.findByRole('option', { name: 'Oman' })
  fireEvent.keyDown(country, { key: 'Enter' })
  expect((country as HTMLInputElement).value).toBe('Oman')
  expect((screen.getByLabelText('City') as HTMLInputElement).value).toBe('')
  expect((screen.getByLabelText('Area') as HTMLInputElement).disabled).toBe(true)
  expect(screen.getByText(/Emptied because it depends/).textContent).toContain('City, Area')
})

test('conditions compare numbers, texts and nothing, and a hidden field counts as empty', () => {
  expect([holds({ field: 'x', op: '>', value: 9 }, '10.50'), holds({ field: 'x', op: '=', value: true }, false), holds({ field: 'x', op: 'in', value: ['a', 'b'] }, 'b'), holds({ field: 'x', op: '!=', value: 'a' }, null)])
    .toEqual([true, false, true, true])
  const when = (field: string) => ({ widget: '', hint: '', hint_ar: '', width: 1, show: [{ field, op: 'is_not_empty' }] })
  layouts['shop'] = { layout: 'page', sections: [], fields: { city: when('country'), rent: when('city') } }
  expect([...hiddenFields('shop', place, { country: null, city: 2 })]).toEqual(['city', 'rent'])
  expect([...hiddenFields('shop', place, { country: 1, city: 2 })]).toEqual([])
})

test('a new record is made step by step, and what is not shown is not sent', async () => {
  const shop: Entity = { ...place, screen: { ...place.screen, sections: [{ title: 'Name', title_ar: 'الاسم', columns: 2, fields: ['name'] }, { title: 'Money', title_ar: 'المال', columns: 2, fields: ['rent'] }] } }
  answers['GET meta'] = [200, { ...meta, entities: { shop } }]
  answers['POST records/shop'] = [422, { error: { code: 'validation', message: '', fields: { name: 'duplicate' } } }]
  layouts['shop'] = { layout: 'steps', sections: [], fields: { rent: { widget: '', hint: 'per month', hint_ar: '', width: 2, show: [{ field: 'name', op: '!=', value: 'Free' }] } } }
  go('/e/shop/new')
  render(<App />)
  fireEvent.click(await screen.findByRole('button', { name: 'Next' }))
  expect(await screen.findByText('A value is needed.')).toBeTruthy()
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Corner' } })
  fireEvent.click(screen.getByRole('button', { name: 'Next' }))
  fireEvent.change(await screen.findByPlaceholderText('per month'), { target: { value: '5' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save' }))
  expect(await screen.findByText('This exists already.')).toBeTruthy() // back at the step with the mistake
  await waitFor(() => expect(screen.getByLabelText('Name').closest('[hidden]')).toBeNull())
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Free' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save' }))
  await waitFor(() => expect(sent.filter(s => s.address === 'POST records/shop').map(s => s.body)).toEqual([{ values: { name: 'Corner', rent: '5' } }, { values: { name: 'Free' } }]))
})

test('the assistant fills in the form field by field, can be stopped, and never saves', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    const shop: Entity = { ...place, fields: { ...place.fields, seats: { ...place.fields.rent!, type: 'integer', label: 'Seats' }, rooms: { ...place.fields.rent!, type: 'integer', label: 'Rooms' } }, screen: { ...place.screen, sections: [{ title: 'Size', title_ar: 'الحجم', columns: 2, fields: ['seats', 'rooms'] }] } }
    answers['GET meta'] = [200, { ...meta, entities: { shop }, assistant: { use: true, see: false, entity: 'shop', examples: [] } }]
    answers['POST assistant/fills'] = [201, { ok: true }]
    const notes = () => sent.filter(s => s.address === 'POST assistant/fills').map(s => s.body)
    go('/e/shop/new?seats=4&rooms=9&filled=1&watch=1')
    const page = render(<App />)
    await screen.findByText('The assistant fills in: Seats (1 of 2)')
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true)
    await act(() => vi.advanceTimersByTimeAsync(950))
    expect((screen.getByLabelText('Seats') as HTMLInputElement).value).toBe('4')
    fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
    await act(() => vi.advanceTimersByTimeAsync(3000))
    expect([(screen.getByLabelText('Rooms') as HTMLInputElement).value]).toEqual([''])
    screen.getByText('Stopped after 1 of 2 fields. Nothing was saved.')
    expect(notes()).toEqual([{ entity: 'shop', fields: ['seats'], stopped: true }])
    page.unmount()
    go('/e/shop/new?seats=4&rooms=9&filled=1&watch=1')
    render(<App />)
    await screen.findByText('The assistant fills in: Seats (1 of 2)')
    await act(() => vi.advanceTimersByTimeAsync(950))
    await act(() => vi.advanceTimersByTimeAsync(950))
    screen.getByText('The assistant has filled in 2 fields. Check them, then save.')
    expect([(screen.getByLabelText('Rooms') as HTMLInputElement).value, notes().at(-1)]).toEqual(['9', { entity: 'shop', fields: ['seats', 'rooms'], stopped: false }])
    expect(sent.some(s => s.address.startsWith('POST records'))).toBe(false)
  } finally {
    vi.useRealTimers()
  }
})

test('an administrator without a role reads on the first page how the other pages are reached', async () => {
  answers['GET meta'] = [200, { ...meta, entities: {}, modules: [], reports: {}, person: { ...meta.person, admin: true, roles: [] } }]
  go('/')
  const page = render(<App />)
  await screen.findByText(/The other pages belong to roles/)
  expect(screen.getAllByRole('link', { name: 'People and units' }).length).toBeGreaterThan(0)
  page.unmount()
  answers['GET meta'] = [200, { ...meta, person: { ...meta.person, admin: true, roles: ['owner'] } }]
  render(<App />)
  await screen.findByRole('navigation', { name: 'Menu' })
  expect(screen.queryByText(/The other pages belong to roles/)).toBeNull()
})

test('across the top, the groups that find no room are behind one button', async () => {
  const before = look.navigation
  Object.assign(look, { navigation: 'top' })
  try {
    answers['GET meta'] = [200, { ...meta, modules: Array.from({ length: 12 }, (_, i) => ({ key: `m${i}`, label: `Module ${i}`, label_ar: `م ${i}`, entities: ['shop'] })) }]
    go('/')
    render(<App />)
    const menu = await screen.findByRole('navigation', { name: 'Menu' })
    expect(menu.querySelectorAll('summary').length).toBeLessThan(6)
    expect(menu.querySelectorAll('a[href="/e/shop"]').length).toBe(12)
    const more = screen.getByText('All pages').closest('details')!
    more.open = true
    fireEvent.click(more.querySelector('a')!)
    expect(more.open).toBe(false)
  } finally {
    Object.assign(look, { navigation: before })
  }
})
