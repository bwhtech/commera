import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  groupItems,
  isPlainPayment,
  labelTabs,
  nextSort,
  nextStep,
  ledgerRows,
  paymentRows,
  shownPaymentMethod,
  unitsToShip,
  partShipped,
} from '../../src/components/order/orderView.js'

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
  assert.equal(labelTabs(tabs, { to_ship: 0 }, true)[1].label, 'To ship (0)')
})

test('a second click turns the sort round; a new column starts newest first, names a to z', () => {
  assert.deepEqual(nextSort({ key: 'date', direction: 'desc' }, 'date'), { key: 'date', direction: 'asc' })
  assert.deepEqual(nextSort({ key: 'date', direction: 'desc' }, 'total'), { key: 'total', direction: 'desc' })
  assert.deepEqual(nextSort({ key: 'date', direction: 'desc' }, 'customer'), { key: 'customer', direction: 'asc' })
})

test('a part-shipped order splits into what is to ship and what went out', () => {
  const groups = groupItems([line(2, 2), line(2, 1), line(1, 0)])
  assert.equal(groups.split, true)
  assert.deepEqual(groups.toShip.map((row) => row.qty), [1, 1])
  assert.deepEqual(groups.shipped.map((row) => row.qty), [2, 1])
  assert.equal(groups.toShipUnits, 2)
  assert.equal(groups.shippedUnits, 3)
})

test('a line that went out in part is in both groups, with the units and amount each holds', () => {
  const discounts = [{ label: 'SAVE10', amount: 30 }]
  const groups = groupItems([line(3, 1, { amount: 300, discounts })])
  assert.equal(groups.split, true)
  assert.deepEqual(groups.toShip.map((row) => [row.qty, row.amount, row.discounts]), [[2, 200, discounts]])
  assert.deepEqual(groups.shipped.map((row) => [row.qty, row.amount, row.discounts]), [[1, 100, []]])
  assert.equal(groups.toShipUnits, 2)
  assert.equal(groups.shippedUnits, 1)
})

test('an order nothing or everything of which has shipped is one list', () => {
  assert.equal(groupItems([line(1, 0), line(2, 0)]).split, false)
  assert.equal(groupItems([line(1, 1), line(2, 2)]).split, false)
})

test('units to ship leave out what a supplier ships and what already went out', () => {
  assert.equal(unitsToShip([line(2, 1), line(3, 0), line(1, 1), line(3, 0, { delivered_by_supplier: 1 })]), 4)
})

test('a paid order says how it was paid', () => {
  assert.deepEqual(paymentRows(order({ paid_amount: 500 })), [{ key: 'paid', label: 'Paid · Razorpay', amount: 500 }])
})

test('a refund shows what went back and what the store kept', () => {
  const refunded = { paid_amount: 500, refunded_amount: 500, refunded_on: '2026-11-02', payment_state: { key: 'refunded' } }
  const rows = paymentRows(order(refunded))
  assert.equal(rows[1].at, '2026-11-02')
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
  assert.equal(
    nextStep(order({ state: { key: 'partly_fulfilled' }, items: [line(3, 1), line(1, 0), line(2, 2)] })),
    '3 units still have to ship. Pack them, then mark them as shipped.',
  )
  assert.match(nextStep(order()), /Ready to ship/)
  assert.equal(nextStep(order({ state: { key: 'returned' }, payment_state: { key: 'refunded' } })), null)
  assert.equal(nextStep(order({ state: { key: 'shipped' } })), null)
})

test('paid, cash on delivery and not charged read as text; anything to look at is a badge', () => {
  assert.equal(isPlainPayment({ key: 'paid' }), true)
  assert.equal(isPlainPayment({ key: 'cod' }), true)
  assert.equal(isPlainPayment({ key: 'pending' }), false)
  assert.equal(isPlainPayment({ key: 'not_charged' }), true)
  assert.equal(isPlainPayment({ key: 'refunded' }), false)
})

test('each refund is its own dated row naming its payment entry', () => {
  const refunds = [
    { name: 'ACC-PAY-1', amount: 200, date: '2026-11-02' },
    { name: 'ACC-PAY-2', amount: 300, date: '2026-11-05' },
  ]
  const rows = paymentRows(order({ paid_amount: 500, refunded_amount: 500, refunds, payment_state: { key: 'refunded' } }))
  assert.deepEqual(
    rows.map((row) => [row.key, row.amount, row.at, row.entry]),
    [
      ['paid', 500, undefined, undefined],
      ['refund-ACC-PAY-1', -200, '2026-11-02', 'ACC-PAY-1'],
      ['refund-ACC-PAY-2', -300, '2026-11-05', 'ACC-PAY-2'],
      ['net', 0, undefined, undefined],
    ],
  )
})

test('a partly shipped order counts the units that went out against the whole order', () => {
  const items = [
    { qty: 2, delivered_qty: 2, amount: 2 },
    { qty: 3, delivered_qty: 1, amount: 3 },
    { qty: 2, delivered_qty: 0, amount: 2 },
  ]
  assert.deepEqual(partShipped({ state: { key: 'partly_fulfilled' }, items }), { shipped: 3, total: 7 })
  assert.equal(partShipped({ state: { key: 'shipped' }, items }), null)
})

test('the payment card drops a lone row that only repeats its heading and total', () => {
  assert.deepEqual(ledgerRows(order({ paid_amount: 500 })), [])
  assert.equal(ledgerRows(order({ payment_state: { key: 'cod' } }))[0].label, 'To collect on delivery')
  assert.deepEqual(ledgerRows(order({ payment_state: { key: 'pending' } })), [])
  assert.deepEqual(ledgerRows(order({ paid_amount: 300 })), [{ key: 'paid', label: 'Paid · Razorpay', amount: 300 }])
  const refunded = { paid_amount: 500, refunded_amount: 200, refunded_on: '2026-11-02', payment_state: { key: 'partially_refunded' } }
  assert.deepEqual(
    ledgerRows(order(refunded)).map((row) => row.key),
    ['paid', 'refunded', 'net'],
  )
})

test('the method sits beside the payment state unless the state already names it', () => {
  assert.equal(shownPaymentMethod(order({ payment_state: { key: 'paid', label: 'Paid' } })), 'Razorpay')
  const cod = { payment_state: { key: 'cod', label: 'Cash on delivery' }, payment_method: 'Cash on delivery' }
  assert.equal(shownPaymentMethod(order(cod)), null)
  assert.equal(shownPaymentMethod(order({ payment_method: null })), null)
})
