import assert from 'node:assert/strict'
import { test } from 'node:test'
import { groupItems, labelTabs, nextSort, nextStep, paymentRows, unitsToShip } from '../../src/components/order/orderView.js'

const line = (qty, delivered_qty, extra = {}) => ({ qty, delivered_qty, delivered_by_supplier: 0, ...extra })

const order = (overrides = {}) => ({
  state: { key: 'to_fulfil' },
  payment_state: { key: 'paid' },
  payment_method: 'Razorpay',
  paid_amount: 0,
  refunded_amount: 0,
  grand_total: 500,
  can_fulfil: true,
  items: [line(2, 0)],
  ...overrides,
})

test('only the work queues carry their count, and only once there is one', () => {
  const tabs = [
    { label: 'All', value: 'all' },
    { label: 'To ship', value: 'to_ship', counted: true },
    { label: 'Unpaid', value: 'unpaid', counted: true },
  ]
  assert.deepEqual(labelTabs(tabs, { all: 9, to_ship: 3, unpaid: 0 }), [
    { value: 'all', label: 'All' },
    { value: 'to_ship', label: 'To ship (3)' },
    { value: 'unpaid', label: 'Unpaid' },
  ])
  assert.equal(labelTabs(tabs, undefined)[1].label, 'To ship')
})

test('a second click turns the sort round; a new column starts newest first, names a to z', () => {
  assert.deepEqual(nextSort({ key: 'date', direction: 'desc' }, 'date'), { key: 'date', direction: 'asc' })
  assert.deepEqual(nextSort({ key: 'date', direction: 'desc' }, 'total'), { key: 'total', direction: 'desc' })
  assert.deepEqual(nextSort({ key: 'date', direction: 'desc' }, 'customer'), { key: 'customer', direction: 'asc' })
})

test('a part-shipped order splits into what is to ship and what went out', () => {
  const groups = groupItems([line(2, 2), line(2, 1), line(1, 0)])
  assert.equal(groups.split, true)
  assert.equal(groups.toShip.length, 2)
  assert.equal(groups.shipped.length, 1)
  assert.equal(groups.toShipUnits, 2)
  assert.equal(groups.shippedUnits, 3)
})

test('an order nothing or everything of which has shipped is one list', () => {
  assert.equal(groupItems([line(1, 0), line(2, 0)]).split, false)
  assert.equal(groupItems([line(1, 1), line(2, 2)]).split, false)
})

test('a supplier-shipped line is not the store’s to ship', () => {
  assert.equal(unitsToShip([line(2, 1), line(3, 0, { delivered_by_supplier: 1 })]), 1)
})

test('a paid order says how it was paid', () => {
  assert.deepEqual(paymentRows(order({ paid_amount: 500 })), [{ key: 'paid', label: 'Paid · Razorpay', amount: 500 }])
})

test('a refund shows what went back and what the store kept', () => {
  const rows = paymentRows(order({ paid_amount: 500, refunded_amount: 500, payment_state: { key: 'refunded' } }))
  assert.deepEqual(
    rows.map((row) => [row.key, row.amount]),
    [
      ['paid', 500],
      ['refunded', -500],
      ['net', 0],
    ],
  )
})

test('an unpaid order says what is owed, cash on delivery what is to collect', () => {
  const pending = paymentRows(order({ payment_state: { key: 'pending' }, payment_method: 'Bank Transfer' }))
  assert.deepEqual(pending, [{ key: 'due', label: 'Payment pending · Bank Transfer', amount: 500 }])
  const cod = paymentRows(order({ payment_state: { key: 'cod' } }))
  assert.equal(cod[0].label, 'To collect on delivery')
})

test('a cancelled order that took no money owes nothing', () => {
  assert.deepEqual(paymentRows(order({ state: { key: 'cancelled' }, payment_state: { key: 'pending' } })), [])
})

test('the next step is named only when the owner has something to do', () => {
  assert.match(nextStep(order({ state: { key: 'confirmation_pending' }, payment_state: { key: 'cod' } })), /confirm/)
  assert.match(nextStep(order({ payment_state: { key: 'pending' } })), /not paid/)
  assert.equal(nextStep(order({ state: { key: 'partly_fulfilled' }, items: [line(3, 1)] })), '2 items still have to ship.')
  assert.match(nextStep(order()), /Ready to ship/)
  assert.equal(nextStep(order({ state: { key: 'returned' }, payment_state: { key: 'refunded' } })), null)
  assert.equal(nextStep(order({ state: { key: 'shipped' } })), null)
})
