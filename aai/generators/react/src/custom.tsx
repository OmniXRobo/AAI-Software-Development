import type { ReactNode } from 'react'
import type { Labels, Row, Value } from './types'

// Your own parts of the user interface. This file belongs to you: AAI creates it once and never overwrites it.

/** Own pages, shown in the menu: { path: '/planning', label: 'Planning', label_ar: 'التخطيط', show: () => <Planning /> } */
export const pages: (Labels & { path: string; show: () => ReactNode })[] = []

/** Own display of a field in tables, by "entity.field": { 'employee.status': value => <b>{value}</b> } */
export const cells: Record<string, (value: Value, row: Row) => ReactNode> = {}
