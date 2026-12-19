import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  HIDE_BELOW_CLASSES,
  buildGridColumns,
  columnClass,
  skeletonColumnCount,
  visibleColumns,
} from '../../src/components/list/columns.js'

const COLUMNS = [
  { key: 'name', width: { base: 'minmax(0,1fr)', sm: 'minmax(12rem,1fr)', xl: 'minmax(14rem,2fr)' } },
  { key: 'city', width: '8rem', hideBelow: 'lg' },
  { key: 'spent', width: '8rem', align: 'end' },
  { key: 'since', width: { lg: '9rem', xl: 'minmax(9rem,1fr)' }, hideBelow: 'lg' },
  { key: 'secret', width: '4rem', hidden: true },
]

test('visibleColumns drops hidden columns', () => {
  assert.deepEqual(
    visibleColumns(COLUMNS).map((column) => column.key),
    ['name', 'city', 'spent', 'since'],
  )
})

test('columnClass joins the static hide class with the column class', () => {
  assert.equal(columnClass({ hideBelow: 'lg' }), 'max-lg:hidden')
  assert.equal(columnClass({ hideBelow: 'sm', class: 'ps-6' }), 'max-sm:hidden ps-6')
  assert.equal(columnClass({ class: 'ps-6' }), 'ps-6')
  assert.equal(columnClass({}), '')
  assert.deepEqual(Object.values(HIDE_BELOW_CLASSES), ['max-sm:hidden', 'max-md:hidden', 'max-lg:hidden', 'max-xl:hidden'])
})

test('buildGridColumns emits only the breakpoints where tracks change', () => {
  assert.deepEqual(buildGridColumns(COLUMNS), {
    base: ['minmax(0,1fr)', '8rem'],
    sm: ['minmax(12rem,1fr)', '8rem'],
    lg: ['minmax(12rem,1fr)', '8rem', '8rem', '9rem'],
    xl: ['minmax(14rem,2fr)', '8rem', '8rem', 'minmax(9rem,1fr)'],
  })
})

test('buildGridColumns returns a plain array when one tier covers every width', () => {
  assert.deepEqual(buildGridColumns([{ key: 'a' }, { key: 'b', width: 'auto' }]), ['minmax(0,1fr)', 'auto'])
  assert.deepEqual(buildGridColumns([{ key: 'a', width: { md: '10rem' } }]), {
    base: ['minmax(0,1fr)'],
    md: ['10rem'],
  })
})

test('skeletonColumnCount counts the cells shown at a breakpoint', () => {
  assert.equal(skeletonColumnCount(COLUMNS, null, 'base'), 2)
  assert.equal(skeletonColumnCount(COLUMNS, null, 'md'), 2)
  assert.equal(skeletonColumnCount(COLUMNS, null, 'lg'), 4)
  assert.equal(skeletonColumnCount(COLUMNS, null, 'xl'), 4)
  assert.equal(skeletonColumnCount(COLUMNS, ['1fr', 'auto', 'auto'], 'xl'), 3)
  assert.equal(skeletonColumnCount(COLUMNS, { base: ['1fr'], lg: ['1fr', 'auto'] }, 'md'), 1)
  assert.equal(skeletonColumnCount(COLUMNS, { base: ['1fr'], lg: ['1fr', 'auto'] }, 'xl'), 2)
})
