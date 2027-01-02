import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'
import type { Entity, Meta } from '../src/types'

const ADMIN = process.env.APP_ADMIN_PASSWORD ?? ''
const mark = process.env.APP_MARK ?? Date.now().toString(36) // the same after a failed test, when Playwright starts a new process
const KEEPER = { name: `keeper-${mark}`, password: `Browser-check-${mark}` }

async function signIn(page: Page, name: string, password: string) {
  await page.goto('/')
  await page.getByLabel('User name').fill(name)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('navigation', { name: 'Menu' })).toBeVisible()
}

async function openPage(page: Page, name: string) { // with the menu across the top, or a closed group, the page is behind the name of its group
  const link = page.locator('#menu a').filter({ hasText: name })
  if (!(await link.isVisible())) await page.locator('#menu details').filter({ hasText: name }).locator('summary').click()
  await link.click()
}

async function clean(page: Page, where: string) {
  await expect(page.getByText(/^(Loading…|جارٍ التحميل…)$/)).toHaveCount(0)
  const found = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze()
  expect(found.violations.map(v => `${where}: ${v.id} ${v.nodes.map(n => n.target).join(' ')}`)).toEqual([])
}

const errors: string[] = []
test.beforeEach(({ page }) => {
  errors.length = 0
  page.on('pageerror', e => errors.push(String(e)))
  page.on('console', m => m.type() === 'error' && !m.text().includes('Failed to load resource') && errors.push(m.text()))
})
test.afterEach(() => expect(errors).toEqual([]))

test('the administrator adds a unit and a person who has every role', async ({ page }) => {
  await signIn(page, 'admin', ADMIN)
  await openPage(page, 'People and units')
  await page.getByRole('button', { name: 'New: Unit' }).click()
  await page.getByLabel('Code').fill(`C-${mark}`)
  await page.getByLabel('Name', { exact: true }).fill('Head office')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('button', { name: `C-${mark}` })).toBeVisible()
  // The person works in a department: whoever sees only the own department would see nothing in a company.
  await page.getByRole('button', { name: 'New: Unit' }).click()
  await page.getByLabel('Kind').selectOption('department')
  await page.getByLabel('Code').fill(`D-${mark}`)
  await page.getByLabel('Name', { exact: true }).fill('Operations')
  await page.getByLabel('Belongs to').selectOption({ label: `C-${mark} Head office` })
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('button', { name: `D-${mark}` })).toBeVisible()
  await page.getByRole('button', { name: 'New: Person' }).click()
  const box = page.getByRole('dialog')
  await box.getByLabel('User name').fill(KEEPER.name)
  await box.getByLabel('Name', { exact: true }).fill('Keeper')
  await box.getByLabel('Unit').selectOption({ label: `D-${mark} Operations` })
  await box.getByLabel('Password').fill('First-password-9876')
  for (const role of await box.getByRole('group', { name: 'Roles' }).getByRole('checkbox').all()) await role.check()
  for (const kind of await box.locator('fieldset.limit').all()) { // the first choice is "all"
    const all = kind.getByRole('checkbox').first()
    if (!(await all.isChecked())) await all.check()
  }
  await clean(page, 'person form')
  await box.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('button', { name: KEEPER.name })).toBeVisible()
  await page.locator('.topbar .who').click()
  await page.getByRole('button', { name: 'Sign out' }).click()
  // The person must choose an own password first.
  await page.getByLabel('User name').fill(KEEPER.name)
  await page.getByLabel('Password').fill('First-password-9876')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByLabel('Present password').fill('First-password-9876')
  await page.getByLabel('New password').fill(KEEPER.password)
  await page.getByRole('button', { name: 'Change password' }).click()
  await expect(page.getByRole('navigation', { name: 'Menu' })).toBeVisible()
})

async function appearance(page: Page, theme: string) {
  await page.getByLabel('Appearance').click()
  await page.getByRole('button', { name: theme, exact: true }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', theme.toLowerCase())
}

for (const language of ['English', 'Arabic']) for (const theme of ['Light', 'Dark', 'Premium']) {
  test(`every page of the menu is accessible: ${language}, ${theme}`, async ({ page }) => {
    await signIn(page, 'admin', ADMIN)
    await appearance(page, theme)
    if (language === 'Arabic') {
      const meta = await (await page.request.get('/api/meta')).json() as Meta
      test.skip(!meta.languages.includes('ar'), 'The blueprint names no Arabic.')
      await page.getByRole('button', { name: 'العربية' }).click()
      await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
    }
    const all = async () => page.locator('#menu a').evaluateAll(links => links.map(a => a.getAttribute('href')!))
    for (const path of [...await all(), '/account', '/notes']) {
      await page.goto(path)
      await clean(page, path)
      const wide = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth)
      expect(wide, `${path} is wider than the window`).toBe(false)
    }
  })
}

test('every page of the menu opens for a person who has every role', async ({ page }) => {
  test.setTimeout(400_000)
  await signIn(page, KEEPER.name, KEEPER.password)
  const links = await page.locator('#menu a').evaluateAll(all => all.map(a => a.getAttribute('href')!))
  for (const path of links) {
    await page.goto(path)
    await expect(page.locator('#content h1'), path).toBeVisible()
    await expect(page.getByText(/^(Loading…|جارٍ التحميل…)$/)).toHaveCount(0)
    expect(await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth), `${path} is wider than the window`).toBe(false)
  }
})

/** A field for free words: the title, otherwise the first one. The title of a leave request is its kind, which is chosen and not typed. */
const typed = (e: Entity) => [e.title[0]!, ...Object.keys(e.fields)].find(n => e.fields[n]?.type === 'text' && e.fields[n]!.writable && !e.fields[n]!.values.length)
const simple = (e: Entity) => e.can.create && !e.screen.hidden && Object.values(e.fields).every(f => !(f.required && f.writable && f.type === 'reference')) && typed(e)
/** A table with an own title first. */
const plain = (meta: Meta) => { const all = Object.entries(meta.entities).filter(([, x]) => simple(x)); return all.find(([, x]) => typed(x) === x.title[0]) ?? all[0] }

test('language and appearance change nothing that is typed, and both stay after a reload', async ({ page }) => {
  await signIn(page, KEEPER.name, KEEPER.password)
  const meta = await (await page.request.get('/api/meta')).json() as Meta
  test.skip(!meta.languages.includes('ar'), 'The blueprint names no Arabic.')
  const found = plain(meta)
  test.skip(!found, 'No form has a field for free words without a choice of other records.')
  const [name, e] = found!
  await page.goto(`/e/${name}/new`)
  const field = e.fields[typed(e)!]!
  await page.getByLabel(field.label, { exact: true }).first().fill(`k${mark}`)
  await appearance(page, 'Premium')
  await page.getByRole('button', { name: 'العربية' }).click()
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
  await expect(page.getByLabel(field.label_ar, { exact: true }).first()).toHaveValue(`k${mark}`)
  page.on('dialog', d => void d.accept())
  await page.reload()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'premium')
  await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
})

test('records with states are also there as a board, and the search opens a page', async ({ page }) => {
  await signIn(page, KEEPER.name, KEEPER.password)
  const meta = await (await page.request.get('/api/meta')).json() as Meta
  const flow = Object.entries(meta.entities).find(([, x]) => x.workflow && x.can.read && !x.screen.hidden)
  test.skip(!flow, 'No table has a workflow.')
  const [name, e] = flow!
  await page.goto(`/e/${name}`)
  await page.getByRole('button', { name: 'Board' }).click()
  await expect(page.locator('.lane')).toHaveCount(Object.keys(e.workflow!.states).length)
  await clean(page, `${name}: board`)
  await page.getByRole('combobox', { name: 'Find a page or a record' }).fill(e.plural)
  await page.getByRole('option', { name: e.plural, exact: true }).click()
  await expect(page.locator('table')).toBeVisible()
})

test('a record is created, found, changed and stays after a reload', async ({ page }) => {
  await signIn(page, KEEPER.name, KEEPER.password)
  const meta = await (await page.request.get('/api/meta')).json() as Meta
  const found = plain(meta)
  test.skip(!found, 'No form has a field for free words without a choice of other records.')
  const [name, e] = found!
  await page.goto(`/e/${name}`)
  await page.getByRole('link', { name: 'New', exact: true }).click()
  const save = page.getByRole('button', { name: 'Save' }), next = page.getByRole('button', { name: 'Next', exact: true })
  await save.or(next).click() // empty: every needed field says so
  await expect(page.locator('.wrong').first()).toContainText('A value is needed.')
  await clean(page, `${name}: empty form`)
  const title = typed(e)!
  const fill = async (word: string) => { // a form can have several steps or tabs
    for (const [n, f] of Object.entries(e.fields)) {
      if (!f.writable || (!f.required && n !== title)) continue
      const input = page.getByLabel(f.label, { exact: true }).first(), group = page.getByRole('radiogroup', { name: f.label, exact: true })
      while (await next.isVisible() && !(await input.isVisible())) await next.click()
      for (const tab of await page.locator('form [role=tab]').all()) if (!(await input.isVisible())) await tab.click()
      if (await group.count()) await group.getByText(f.type === 'boolean' ? 'Yes' : f.values[0]!.label, { exact: true }).click()
      else if (await input.getAttribute('type') === 'checkbox') await input.check()
      else if (f.values.length) await input.selectOption(String(f.values[0]!.value))
      else if (f.type === 'boolean') await input.selectOption('true')
      else if (f.type === 'date') await input.fill(`${2030 + test.info().retry}-06-15`) // a second try must not ask for days that the first one has taken
      else if (f.type === 'datetime') await input.fill('2030-06-15T09:30')
      else if (f.type === 'text') await input.fill(`${word}${n}`.slice(0, f.length || 40))
      else await input.fill(String(Math.max(1, Number(f.min ?? 1))))
    }
    while (await next.isVisible()) await next.click()
  }
  await fill(`a${mark}`)
  await save.click()
  await expect(page.getByRole('button', { name: 'Edit' })).toBeVisible()
  await clean(page, `${name}: record`)
  await page.goto(`/e/${name}`)
  await page.getByRole('searchbox').fill(`a${mark}`)
  await page.getByRole('searchbox').press('Enter')
  await expect(page.locator('tbody tr')).toHaveCount(1)
  await page.locator('tbody a').first().click()
  await page.getByRole('button', { name: 'Edit' }).click()
  const changed = `b${mark}`
  await page.getByLabel(e.fields[title]!.label, { exact: true }).first().fill(changed)
  await page.getByRole('button', { name: 'Save' }).click()
  const shown = title === e.title[0] ? page.getByRole('heading', { level: 1 }) : page.locator('#content').getByText(changed).first()
  await expect(shown).toContainText(changed)
  await page.reload()
  await expect(shown).toContainText(changed)
})

test('on a telephone the menu opens and nothing is wider than the window', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 740 })
  await page.goto('/')
  await page.getByLabel('User name').fill('admin')
  await page.getByLabel('Password').fill(ADMIN)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByRole('button', { name: 'Menu' }).click()
  await page.locator('#menu a').nth(1).click()
  await expect(page.locator('#menu')).toBeHidden()
  await clean(page, 'telephone')
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth)).toBe(true)
})
