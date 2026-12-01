import assert from 'node:assert/strict'
import { test } from 'node:test'
import { pageChoices, previewPages } from '../../src/data/newProductPages.js'
import { PHOTO_ICON, productIcon } from '../../src/data/productIcons.js'

const row = (attribute, values) => ({ attribute, values, open: false })
const color = row('Color', ['Black', 'White'])
const size = row('Size', ['S', 'M'])
const material = row('Material', ['Cotton'])

test('the Group by option makes one page per value, named as create_product names it', () => {
  assert.deepEqual(previewPages('Linen shirt ', [color, size]), [
    { key: 'Color:Black', value: 'Black', title: 'Linen shirt - Black' },
    { key: 'Color:White', value: 'White', title: 'Linen shirt - White' },
  ])
})

test('no options, or sizes alone, make a single page', () => {
  assert.deepEqual(previewPages('Mug', []).map((page) => page.title), ['Mug'])
  assert.deepEqual(previewPages('Tee', [size]).map((page) => page.title), ['Tee'])
})

test('the other options combine into the choices on each page', () => {
  assert.deepEqual(pageChoices([color, size, material]), {
    label: 'Size · Material',
    combos: ['S · Cotton', 'M · Cotton'],
  })
})

test('sizes alone are picked on the single page', () => {
  assert.deepEqual(pageChoices([size]), { label: 'Size', combos: ['S', 'M'] })
})

test('an option with no values yet adds no choices', () => {
  assert.deepEqual(pageChoices([color, row('Size', [])]), { label: '', combos: [] })
})

test('the icon comes from the title, case-insensitively', () => {
  assert.equal(productIcon('Nova PHONE', '').name, 'phone')
  assert.equal(productIcon('Oversized T-shirt', '').name, 'shirt')
  assert.equal(productIcon('Cargo pants', '').name, 'pants')
})

test('headphones are not read as a phone', () => {
  assert.equal(productIcon('Studio headphones', '').name, 'headphones')
})

test('a title that names nothing falls back to the collection, then to a photo', () => {
  assert.equal(productIcon('Weekend classic', 'Shoes').name, 'shoe')
  assert.equal(productIcon('Weekend classic', 'Gifts'), PHOTO_ICON)
})
