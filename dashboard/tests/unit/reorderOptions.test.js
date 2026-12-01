import assert from 'node:assert/strict'
import { test } from 'node:test'
import { moveOptionRow, optionPayload } from '../../src/data/optionSizes.js'
import { newProductPageOption } from '../../src/data/product.js'

const row = (attribute, values) => ({ attribute, values, open: false })
const color = row('Color', ['Red', 'Blue'])
const size = row('Size', ['S', 'M'])
const material = row('Material', ['Cotton'])

test('dragging Size above Color sends Size first', () => {
  const moved = moveOptionRow([color, size], 1, 0)
  assert.deepEqual(optionPayload(moved), [
    { attribute: 'Size', values: ['S', 'M'] },
    { attribute: 'Color', values: ['Red', 'Blue'] },
  ])
})

test('the moved first option makes the pages', () => {
  assert.equal(newProductPageOption(moveOptionRow([color, material], 1, 0)).attribute, 'Material')
})

test('a row can move to any position', () => {
  const attributes = (rows) => rows.map((each) => each.attribute)
  assert.deepEqual(attributes(moveOptionRow([color, size, material], 0, 2)), ['Size', 'Material', 'Color'])
  assert.deepEqual(attributes(moveOptionRow([color, size, material], 2, 1)), ['Color', 'Material', 'Size'])
})

test('a move past either end leaves the rows as they are', () => {
  const rows = [color, size]
  assert.equal(moveOptionRow(rows, 0, -1), rows)
  assert.equal(moveOptionRow(rows, 1, 2), rows)
})

test('a move returns a new list and keeps each row with its values', () => {
  const rows = [color, size]
  const moved = moveOptionRow(rows, 0, 1)
  assert.notEqual(moved, rows)
  assert.deepEqual(rows, [color, size])
  assert.equal(moved[1], color)
})

test('the payload leaves out the open state of each picker', () => {
  assert.deepEqual(optionPayload([row('Color', ['Red'])]), [{ attribute: 'Color', values: ['Red'] }])
})
