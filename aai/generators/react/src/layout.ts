import type { Condition, Entity, Value, Values } from './types'

// How the forms were arranged in the designer. What a person may see and change is decided by the server alone.
export interface FieldLook { widget: string; hint: string; hint_ar: string; width: number; show: Condition[] }
interface SectionLook { fields: string[]; fold: boolean; note: string; note_ar: string; show: Condition[] }
interface Layout { layout: 'page' | 'tabs' | 'steps'; sections: SectionLook[]; fields: Record<string, FieldLook> }

export const layouts: Record<string, Layout> = {{SCREENS}}

const NONE: Layout = { layout: 'page', sections: [], fields: {} }
export const layoutOf = (entity: string): Layout => layouts[entity] ?? NONE
/** The server leaves out sections without a visible field, so a section is found by one of its fields. */
export const sectionLook = (entity: string, fields: string[]) => layoutOf(entity).sections.find(s => fields.some(f => s.fields.includes(f)))

const empty = (v: unknown) => v === null || v === undefined || v === ''
function compared(a: Value, b: unknown): number {
  const [x, y] = [Number(a), Number(b)]
  return Number.isNaN(x) || Number.isNaN(y) || typeof a === 'boolean' ? Number(String(a) > String(b)) - Number(String(a) < String(b)) : x - y
}

export function holds(c: Condition, value: Value | undefined): boolean {
  if (c.op === 'is_empty') return empty(value)
  if (c.op === 'is_not_empty') return !empty(value)
  if (empty(value)) return c.op === '!=' // nothing is not the named value
  const v = value as Value
  if (c.op === 'in') return Array.isArray(c.value) && c.value.some(x => compared(v, x) === 0)
  const d = compared(v, c.value)
  return { '=': d === 0, '!=': d !== 0, '<': d < 0, '<=': d <= 0, '>': d > 0, '>=': d >= 0 }[c.op] ?? false
}

/** Fields that are not shown with these values. A hidden field counts as empty for the conditions of the others. */
export function hiddenFields(entity: string, e: Entity, values: Values): Set<string> {
  const { sections, fields } = layoutOf(entity)
  const hidden = new Set<string>()
  const rules = Object.keys(e.fields).map((n): [string, Condition[]] => [n, [...(fields[n]?.show ?? []), ...(sections.find(s => s.fields.includes(n))?.show ?? [])]]).filter(([, all]) => all.length)
  for (let i = 0; i <= rules.length; i++) {
    for (const [n, all] of rules) {
      if (all.every(c => holds(c, hidden.has(c.field) ? null : values[c.field]))) hidden.delete(n)
      else hidden.add(n)
    }
  }
  return hidden
}
