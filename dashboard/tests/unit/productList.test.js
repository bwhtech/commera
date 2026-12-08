import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  nextSort,
  productException,
  sortLabel,
  sortMenu,
  stockSummary,
  tabParams,
  toServerConditions,
} from '../../src/components/product/productList.js'

const live = { disabled: false, published_count: 2, stock: 40, stock_status: 'in_stock' }

test('each tab asks the server for its own products', () => {
  assert.deepEqual(tabParams('all'), {})
  assert.deepEqual(tabParams('published'), { disabled: 0, published: 1 })
  assert.deepEqual(tabParams('unpublished'), { disabled: 0, published: 0 })
  assert.deepEqual(tabParams('archived'), { disabled: 1 })
  assert.deepEqual(tabParams('nonsense'), {})
})

test('a column sorts up, then down, then back to the newest edits', () => {
  const updated = { key: 'updated', direction: 'desc' }
  const up = nextSort(updated, 'price')
  assert.deepEqual(up, { key: 'price', direction: 'asc' })
  const down = nextSort(up, 'price')
  assert.deepEqual(down, { key: 'price', direction: 'desc' })
  assert.deepEqual(nextSort(down, 'price'), updated)
  assert.deepEqual(nextSort(down, 'stock'), { key: 'stock', direction: 'asc' })
})

test('a live product in stock carries no badge', () => {
  assert.equal(productException(live), null)
  assert.equal(productException({ ...live, stock_status: 'low' }), null)
})

test('only the exceptions get a badge, and not on the tab that already names them', () => {
  assert.deepEqual(productException({ ...live, stock_status: 'out' }), { label: 'Out of stock', theme: 'red' })
  assert.deepEqual(productException({ ...live, published_count: 0 }), { label: 'Not published', theme: 'gray' })
  assert.equal(productException({ ...live, published_count: 0 }, 'unpublished'), null)
  assert.deepEqual(productException({ ...live, disabled: true }), { label: 'Archived', theme: 'gray' })
  assert.equal(productException({ ...live, disabled: true }, 'archived'), null)
})

test('stock reads red only at zero, amber when variants run out or low', () => {
  assert.deepEqual(stockSummary(live), { text: '40 in stock', tone: 'text-ink-gray-7', note: '', noteTone: '' })
  assert.deepEqual(stockSummary({ ...live, stock: 0, stock_status: 'out' }).tone, 'text-ink-red-7')
  assert.deepEqual(stockSummary({ ...live, stock: 0, stock_status: 'out', published_count: 0 }).tone, 'text-ink-gray-6')

  const someOut = stockSummary({ ...live, stock: 27, stock_status: 'low', variants_out: 2, variants_low: 2 })
  assert.deepEqual(someOut, { text: '27 in stock', tone: 'text-ink-amber-8', note: '2 variants out', noteTone: 'text-ink-red-7' })
  assert.equal(stockSummary({ ...live, stock_status: 'low', variants_out: 1 }).note, '1 variant out')
  const someLow = stockSummary({ ...live, stock_status: 'low', variants_low: 3 })
  assert.deepEqual([someLow.note, someLow.noteTone], ['3 variants low', 'text-ink-amber-8'])
})

test('the sort menu checks the order the list is in, and names it', () => {
  const picked = []
  const menu = sortMenu({ key: 'updated', direction: 'desc' }, (sort) => picked.push(sort))
  assert.equal(menu[0].label, 'Last edited')
  assert.deepEqual(menu.filter((item) => item.selected).map((item) => item.icon), ['lucide-check'])
  menu.find((item) => item.label === 'Stock, low to high').onClick()
  assert.deepEqual(picked, [{ key: 'stock', direction: 'asc' }])
  assert.equal(sortLabel({ key: 'price', direction: 'desc' }), 'Price, high to low')
})

test('the Filter’s stock labels reach the server as status keys', () => {
  const wire = [
    ['collection', '=', 'Outerwear'],
    ['stock_status', '=', 'Low stock'],
    ['stock_status', 'not in', ['Out of stock', 'In stock']],
    ['stock_status', 'is', 'set'],
  ]
  assert.deepEqual(toServerConditions(wire), [
    ['collection', '=', 'Outerwear'],
    ['stock_status', '=', 'low'],
    ['stock_status', 'not in', ['out', 'in_stock']],
    ['stock_status', 'is', 'set'],
  ])
})
