import assert from 'node:assert/strict'
import { test } from 'node:test'
import { moveOptionRow, moveOptionRowFirst, optionPayload } from '../../src/data/optionSizes.js'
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

test('picking Material in Group by moves it first and keeps the rest in order', () => {
  assert.deepEqual(optionPayload(moveOptionRowFirst([color, size, material], 'Material')), [
    { attribute: 'Material', values: ['Cotton'] },
    { attribute: 'Color', values: ['Red', 'Blue'] },
    { attribute: 'Size', values: ['S', 'M'] },
  ])
})

test('picking the current first option or an unknown one leaves the rows as they are', () => {
  const rows = [color, size]
  assert.equal(moveOptionRowFirst(rows, 'Color'), rows)
  assert.equal(moveOptionRowFirst(rows, 'Weight'), rows)
})

test('a drag that puts Size on top makes Size the Group by value and sends it first', () => {
  const [first, ...rest] = optionPayload(moveOptionRow([color, material, size], 2, 0))
  assert.equal(first.attribute, 'Size')
  assert.deepEqual(rest.map((option) => option.attribute), ['Color', 'Material'])
  assert.equal(newProductPageOption(moveOptionRow([color, material, size], 2, 0)).attribute, 'Size')
})

test('a new option is marked so the server makes it with the product', () => {
  assert.deepEqual(optionPayload([{ ...row('Storage', ['64 GB']), isNew: true }]), [
    { attribute: 'Storage', values: ['64 GB'], is_new: true },
  ])
})

test('only the colors of picked values are sent', () => {
  const picked = { ...row('Color', ['Pink', 'murasaki']), colors: { murasaki: '#884898', sakura: '#fef4f4' } }
  assert.deepEqual(optionPayload([picked]), [
    { attribute: 'Color', values: ['Pink', 'murasaki'], colors: { murasaki: '#884898' } },
  ])
  assert.deepEqual(optionPayload([{ ...color, colors: {} }]), [{ attribute: 'Color', values: ['Red', 'Blue'] }])
})
