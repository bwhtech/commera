import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readDraft } from '../../src/data/useDialogDraft.js'
import { categoryExamples } from '../../src/data/categoryExamples.js'

const EMPTY = { title: '', price: null, collection: '', showOptions: false, optionRows: [] }
const stored = (draft, version = 1) => JSON.stringify({ version, draft })

test('a saved draft comes back field by field', () => {
  const draft = { title: 'Linen shirt', price: '450', collection: 'Shirts', showOptions: true, optionRows: [{ attribute: 'Color', values: ['Red'] }] }
  assert.deepEqual(readDraft(stored(draft), EMPTY), draft)
})

test('nothing saved, unreadable text or another version is the empty draft', () => {
  for (const raw of [null, '', '{not json', '"a string"', '[]', stored({ title: 'Old' }, 0)]) {
    assert.deepEqual(readDraft(raw, EMPTY), EMPTY, String(raw))
  }
})

test('a field of the wrong kind or missing falls back to empty, the rest is kept', () => {
  const draft = { title: 42, price: { amount: 1 }, collection: 'Shirts', optionRows: 'Color' }
  assert.deepEqual(readDraft(stored(draft), EMPTY), { ...EMPTY, collection: 'Shirts' })
})

test('a number box keeps a typed number or text, and drops anything else', () => {
  assert.equal(readDraft(stored({ price: 450 }), EMPTY).price, 450)
  assert.equal(readDraft(stored({ price: '' }), EMPTY).price, '')
  assert.equal(readDraft(stored({ price: [450] }), EMPTY).price, null)
})

test('placeholders follow the store category, and any other category gets the generic ones', () => {
  assert.equal(categoryExamples('Food').productTitle, 'Dark roast coffee beans')
  assert.deepEqual(categoryExamples('').collections, categoryExamples('Other').collections)
  assert.equal(categoryExamples('Garden').productTitle, categoryExamples('Other').productTitle)
})
