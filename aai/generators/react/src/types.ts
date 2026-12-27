// What the server tells about the application and its records (docs/openapi.json).
export type Value = string | number | boolean | null
export type Values = Record<string, Value>
export interface Labels { label: string; label_ar: string }
export interface Choice extends Labels { value: Value }

export interface Field extends Labels {
  type: 'text' | 'integer' | 'decimal' | 'boolean' | 'date' | 'datetime' | 'reference'
  help: string; help_ar: string; required: boolean; length: number; min: Value; max: Value; precision: number; scale: number
  values: Choice[]; default: Value; to: string; cascade: boolean; filter_by: Record<string, string>; period?: string[]; after?: string; format: string; writable: boolean
}
export interface Section { title: string; title_ar: string; columns: number; fields: string[] }
export interface Entity extends Labels {
  plural: string; plural_ar: string; number: string; attachments: boolean; title: string[]; title_ar?: string[] | null
  children: { entity: string; field: string }[]; copies?: { from: string } | null; calendar?: boolean
  fields: Record<string, Field>
  can: Record<'create' | 'read' | 'update' | 'delete', boolean>
  screen: { columns: string[]; sections: Section[]; sort: string; descending: boolean; hidden: boolean }
  workflow: null | {
    states: Record<string, Labels & { final: boolean; hours: number }>
    transitions: Record<string, Labels & { comment: boolean; approvals: boolean; code?: boolean; fields?: string[]; required?: string[] }>
  }
}
export interface Report extends Labels { entity: string; group_by: string; measure: string; field: string; chart: 'bar' | 'table' | 'figure' | 'list'; dashboard: boolean; columns?: string[]; sort?: string; descending?: boolean; on?: string | null; by?: 'day' | 'month' | null; period?: string | null; momentary?: boolean }
export interface Person { id: number; username: string; name: string; admin: boolean; must_change: boolean; org: number | null; roles: string[] }
export interface Meta {
  name: string; name_ar: string; languages: Language[]; currency: string; timezone: string; person: Person
  roles: Record<string, Labels & { closed?: boolean }>; modules: (Labels & { key: string; entities: string[] })[]
  entities: Record<string, Entity>; reports: Record<string, Report>; limited?: boolean; codes?: boolean; has_code?: boolean; settings?: boolean; rights?: boolean; manual?: boolean; defects?: { see: boolean } | null; assistant?: { entity: string; use: boolean; see: boolean; examples: { text: string; text_ar: string }[] } | null; exports?: string[]
  alerts?: boolean; report_filters?: string[]; dashboards?: (Labels & { key: string })[]
}
export type Language = 'en' | 'ar'
export type Theme = 'light' | 'dark' | 'premium'

export interface Row {
  id: number; version: number; number: string; state: string; updated_at: string; updated_by: string; reverses: number | null
  values: Values; labels: Record<string, string>
}
export interface Pending { action: string; by: string; at: string; escalated: boolean; steps: { role: string; need: number; given: string[]; delegates: string[] }[] }
export interface Detail extends Row {
  can: { update: boolean; delete: boolean; actions: string[]; reverse: boolean; copy?: boolean }
  pending: Pending | null
  history: { at: string; actor: string; action: string; from: string; to: string; comment: string }[]
  warnings?: { message: string }[]
  notices?: { label: string; label_ar: string; title: string; from: string; to: string }[]
  hidden?: boolean
  left_out?: { entity: string; title: string; message: string; message_ar: string }[]
}
export interface Page { items: Row[]; total: number; page: number; size: number }
export interface Condition { field: string; op: string; value?: Value | Value[] }
/** The filters above a report: a record of another table by its name, the days from and to, and the moment at. */
export type Scope = Record<string, string>
/** The records behind a report, or behind one of its groups. */
export interface Behind { report: string; group?: string; scope: Scope }
export interface Ask { behind?: Behind; filter: Condition[]; q: string; sort: string; dir: '' | 'asc' | 'desc'; page: number; size: number; columns: string[] }
export interface ReportRows { key: string; left?: string[]; rows: { group: Value; label: string; state?: string; value: string }[] }
export interface Option { id: number; label: string }
