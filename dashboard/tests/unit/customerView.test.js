import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  chartMonths,
  contactLineOf,
  factsOf,
  firstNameOf,
  lifecycleOf,
  orderCountLine,
  orderCountNote,
  SORT_CHOICES,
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

test('the badge tooltip states the rule behind it', () => {
  assert.equal(lifecycleOf({ orders: 2, paid_orders: 1 }, 10).hint, '1 paid order. Repeat starts at 2.')
  assert.equal(lifecycleOf({ orders: 3, paid_orders: 3 }, 10).hint, '3 paid orders. Repeat means 2 or more.')
  assert.equal(lifecycleOf({ orders: 3, paid_orders: 3 }, 200).hint, 'No order in the last 90 days.')
})

test('orders that were all refunded are not a repeat customer, nor a new one', () => {
  assert.equal(lifecycleOf({ orders: 2, paid_orders: 1 }, 10).label, 'New')
  assert.equal(lifecycleOf({ orders: 2, paid_orders: 0 }, 10), null)
})

test('the order count note lists the parts that make up the count, in the Orders list words', () => {
  const note = (orders, paid, cashOnDelivery, pending, refunded) =>
    orderCountNote({
      orders,
      paid_orders: paid,
      cash_on_delivery_orders: cashOnDelivery,
      payment_pending_orders: pending,
      refunded_orders: refunded,
    })
  assert.deepEqual(note(5, 4, 1, 0, 0), ['4 paid', '1 cash on delivery'])
  assert.deepEqual(note(3, 3, 0, 0, 0), ['All paid'])
  assert.deepEqual(note(2, 0, 0, 1, 1), ['1 payment pending', '1 refunded'])
})

test('the order count line says why nothing is spent, when nothing is', () => {
  assert.equal(orderCountLine({ orders: 0, spent: 0, refunded_orders: 0 }), 'No orders yet')
  assert.equal(orderCountLine({ orders: 1, spent: 500, refunded_orders: 0 }), '1 order')
  assert.equal(orderCountLine({ orders: 3, spent: 500, refunded_orders: 1 }), '3 orders')
  assert.equal(orderCountLine({ orders: 2, spent: 0, refunded_orders: 1 }), '2 orders · refunded')
  assert.equal(orderCountLine({ orders: 2, spent: 0, refunded_orders: 0 }), '2 orders · none paid')
})

test('the sort button starts with newest customers', () => {
  assert.deepEqual(SORT_CHOICES[0], { key: 'since', direction: 'desc', label: 'Newest customers' })
  assert.deepEqual(
    SORT_CHOICES.map((choice) => choice.label),
    ['Newest customers', 'Customer name', 'Most orders', 'Highest spent', 'Ordered most recently'],
  )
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

test('the line under the name is the email, else the city, else nothing', () => {
  assert.equal(contactLineOf({ email: 'jo@example.com', city: 'Cairo' }), 'jo@example.com')
  assert.equal(contactLineOf({ email: null, city: 'Cairo' }), 'Cairo')
  assert.equal(contactLineOf({ email: '', city: null }), '')
  assert.equal(contactLineOf({ email: null, city: 'Cairo' }, { cityShown: true }), '')
  assert.equal(contactLineOf({ email: 'jo@example.com', city: 'Cairo' }, { cityShown: true }), 'jo@example.com')
})
