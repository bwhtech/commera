import assert from 'node:assert/strict'
import { test } from 'node:test'
import { limitOptionNames, mergeOptionNames } from '../../src/data/product.js'

test('store and taxonomy options merge once each, A to Z, in the store spelling', () => {
  const merged = mergeOptionNames(['Colour', 'Size'], ['size', 'Age group', 'colour', 'Material'])
  assert.deepEqual(merged, ['Age group', 'Colour', 'Material', 'Size'])
})

test('a taxonomy option takes the spelling of a store attribute the picker hides', () => {
  const merged = mergeOptionNames(['Size'], ['material'], ['Size', 'MATERIAL'])
  assert.deepEqual(merged, ['MATERIAL', 'Size'])
})

test('search keeps every store option and caps the taxonomy ones', () => {
  const names = ['Bag size', 'Belt size', 'Size', 'Sleeve', 'Strap size']
  assert.deepEqual(limitOptionNames(names, { query: 'SIZE', storeNames: ['Size'], limit: 1 }), ['Bag size', 'Size'])
  assert.deepEqual(limitOptionNames(names, { storeNames: ['Sleeve'], limit: 0 }), ['Sleeve'])
})
