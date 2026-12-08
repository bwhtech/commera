import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  chartMonths,
  factsOf,
  firstNameOf,
  lifecycleOf,
  orderCountNote,
  sortMenu,
} from '../../src/components/customer/customerView.js'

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

test('the badge reads the paid orders and how long ago the last order was', () => {
  assert.equal(lifecycleOf({ orders: 0, paid_orders: 0 }, null).label, 'No orders yet')
  assert.equal(lifecycleOf({ orders: 1, paid_orders: 1 }, 10).label, 'New')
  assert.equal(lifecycleOf({ orders: 3, paid_orders: 2 }, 10).label, 'Repeat')
  assert.equal(lifecycleOf({ orders: 3, paid_orders: 3 }, 200).label, 'Lapsed')
})

test('orders that were all refunded are not a repeat customer, nor a new one', () => {
  assert.equal(lifecycleOf({ orders: 2, paid_orders: 1 }, 10).label, 'New')
  assert.equal(lifecycleOf({ orders: 2, paid_orders: 0 }, 10), null)
})

test('the order count note names the paid and the cancelled orders', () => {
  assert.equal(orderCountNote({ orders: 5, paid_orders: 4, cancelled_orders: 1 }), '4 paid · 1 cancelled')
  assert.equal(orderCountNote({ orders: 2, paid_orders: 0, cancelled_orders: 0 }), '0 paid')
  assert.equal(orderCountNote({ orders: 0, paid_orders: 0, cancelled_orders: 1 }), '1 cancelled')
})

test('the sort menu checks the current order and starts with newest customers', () => {
  const picked = []
  const options = sortMenu({ key: 'since', direction: 'desc' }, (next) => picked.push(next))
  assert.equal(options[0].label, 'Newest customers')
  assert.deepEqual(
    options.map((option) => option.selected),
    [true, false, false, false],
  )
  options[3].onClick()
  assert.deepEqual(picked, [{ key: 'spent', direction: 'desc' }])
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
