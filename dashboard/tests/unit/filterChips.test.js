import assert from 'node:assert/strict'
import { test } from 'node:test'
import { appliedConditions, describeCondition } from '../../src/utils/filterChips.js'

const FIELDS = [
  { fieldname: 'grand_total', label: 'Total', fieldtype: 'Currency' },
  { fieldname: 'city', label: 'City', fieldtype: 'Data' },
  { fieldname: 'transaction_date', label: 'Date', fieldtype: 'Date' },
]

test('a number condition reads in words', () => {
  assert.equal(describeCondition({ fieldname: 'grand_total', operator: '>=', value: '5000' }, FIELDS), 'Total at least 5000')
})

test('a like condition drops the wildcards', () => {
  assert.equal(describeCondition({ fieldname: 'city', operator: 'like', value: '%Pune%' }, FIELDS), 'City contains Pune')
})

test('is set and lists read naturally', () => {
  assert.equal(describeCondition({ fieldname: 'city', operator: 'is', value: 'not set' }, FIELDS), 'City is not set')
  assert.equal(describeCondition({ fieldname: 'city', operator: 'in', value: ['Pune', 'Goa'] }, FIELDS), 'City is any of Pune, Goa')
})

test('dates use date words', () => {
  const text = describeCondition({ fieldname: 'transaction_date', operator: '>', value: '2020-01-05' }, FIELDS)
  assert.match(text, /^Date after /)
})

test('only conditions with a value count as applied', () => {
  const rows = [
    { fieldname: 'city', operator: 'equals', value: '' },
    { fieldname: 'city', operator: 'equals', value: 'Pune' },
    { fieldname: 'city', operator: 'in', value: [] },
  ]
  assert.deepEqual(appliedConditions(rows).map(({ index }) => index), [1])
})

test('a money condition shows the store currency', () => {
  const money = (amount) => `₹${amount.toLocaleString('en-IN')}`
  assert.equal(describeCondition({ fieldname: 'grand_total', operator: '>=', value: '7998' }, FIELDS, { money }), 'Total at least ₹7,998')
})
