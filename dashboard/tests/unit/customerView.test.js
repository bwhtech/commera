import assert from 'node:assert/strict'
import { test } from 'node:test'
import { chartMonths, factsOf, firstNameOf, lifecycleOf } from '../../src/components/customer/customerView.js'

const month = (label, spent) => ({ label, spent })

test('the chart waits for four months with money in them, then starts at the first', () => {
  const three = [month('Jan', 0), month('Feb', 10), month('Mar', 0), month('Apr', 20), month('May', 30)]
  assert.deepEqual(chartMonths(three), [])

  const four = [month('Jan', 0), month('Feb', 10), month('Mar', 5), month('Apr', 20), month('May', 30)]
  assert.deepEqual(
    chartMonths(four).map((row) => row.label),
    ['Feb', 'Mar', 'Apr', 'May'],
  )
})

test('a refund month counts as a month with money in it', () => {
  const months = [month('Jan', 10), month('Feb', -10), month('Mar', 5), month('Apr', 5)]
  assert.equal(chartMonths(months).length, 4)
})

test('the badge reads the order count and how long ago the last order was', () => {
  assert.equal(lifecycleOf(0, null).label, 'No orders yet')
  assert.equal(lifecycleOf(1, 10).label, 'New')
  assert.equal(lifecycleOf(3, 10).label, 'Repeat')
  assert.equal(lifecycleOf(3, 200).label, 'Lapsed')
})

test('a button names the customer by their first word', () => {
  assert.equal(firstNameOf('Neha Kapoor'), 'Neha')
  assert.equal(firstNameOf('  Maximiliana Alexandrova-Fitzgerald'), 'Maximiliana')
  assert.equal(firstNameOf(''), '')
  assert.equal(firstNameOf(null), '')
})

test('the rail lists only the facts the customer has', () => {
  const date = (value) => `on ${value}`
  assert.deepEqual(factsOf({}, date), [])

  const facts = factsOf(
    {
      first_order: '2026-10-01',
      days_between_orders: 12,
      payment_mode: 'COD',
      acquisition: { source: 'instagram', campaign: null },
    },
    date,
  )
  assert.deepEqual(
    facts.map((fact) => [fact.label, fact.value]),
    [
      ['First order', 'on 2026-10-01'],
      ['Orders about every', '12 days'],
      ['Usually pays by', 'COD'],
      ['Came from', 'instagram'],
    ],
  )
})
