import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  PACKAGE_STATUS,
  collectionError,
  deriveOrderFulfilmentStatus,
  deriveOrderPaymentBadge,
  emailBreakParts,
  holdReasonsFor,
  orderDueAmount,
  paymentMethodsFor,
  sentenceCase,
  shortOrderName,
} from '../../src/components/order/fulfilmentView.js'

test('shortOrderName extracts trailing sequence number for phones', () => {
  assert.equal(shortOrderName('SAL-ORD-2026-00012'), '#00012')
  assert.equal(shortOrderName('ORD-99'), '#99')
  assert.equal(shortOrderName('CUSTOM'), 'CUSTOM')
})

test('sentenceCase lowers delivery option words after the first character', () => {
  assert.equal(sentenceCase('Standard Delivery'), 'Standard delivery')
  assert.equal(sentenceCase('EXPRESS'), 'Express')
  assert.equal(sentenceCase(''), '')
})

test('emailBreakParts breaks only after dots, hyphens, and before at-sign', () => {
  assert.deepEqual(emailBreakParts('maximiliana.alexandrova-fitzgerald.delacruz@protonmail.com'), [
    'maximiliana.',
    'alexandrova-',
    'fitzgerald.',
    'delacruz',
    '@protonmail.com',
  ])
  assert.deepEqual(emailBreakParts('vikram@gmail.com'), ['vikram', '@gmail.com'])
})

test('deriveOrderFulfilmentStatus reflects to ship, packing, partial, shipped, and delivered', () => {
  assert.equal(
    deriveOrderFulfilmentStatus({ state: { key: 'to_fulfil' }, packages: [], unfulfilled_lines: [{ qty: 2 }] }).label(),
    'To ship',
  )
  assert.equal(
    deriveOrderFulfilmentStatus({
      state: { key: 'delivery_note_drafted' },
      packages: [{ status: 'in_progress' }],
      unfulfilled_lines: [],
    }).label(),
    'Packing',
  )
  assert.equal(
    deriveOrderFulfilmentStatus({
      state: { key: 'partly_fulfilled' },
      packages: [{ status: 'fulfilled' }],
      unfulfilled_lines: [{ qty: 1 }],
    }).label(),
    'Partly shipped',
  )
  assert.equal(
    deriveOrderFulfilmentStatus({
      state: { key: 'fulfilled' },
      packages: [{ status: 'fulfilled' }, { status: 'delivered' }],
      unfulfilled_lines: [],
    }).label(),
    'Shipped',
  )
  assert.equal(
    deriveOrderFulfilmentStatus({
      state: { key: 'delivered' },
      packages: [{ status: 'delivered' }],
      unfulfilled_lines: [],
    }).label(),
    'Delivered',
  )
  assert.equal(
    deriveOrderFulfilmentStatus({ state: { key: 'cancelled' }, packages: [], unfulfilled_lines: [] }).label(),
    'Cancelled',
  )
  assert.equal(
    deriveOrderFulfilmentStatus({
      state: { key: 'Closed' },
      packages: [],
      unfulfilled_lines: [{ qty: 1 }],
    }).label(),
    'Closed',
  )
  assert.deepEqual(
    Object.fromEntries(Object.entries(PACKAGE_STATUS).map(([key, meta]) => [key, meta.label()])),
    { in_progress: 'Packing', on_hold: 'On hold', fulfilled: 'Shipped', delivered: 'Delivered' },
  )
})

test('deriveOrderPaymentBadge handles paid, COD, due, refunded, and cancelled uncharged orders', () => {
  assert.deepEqual(
    deriveOrderPaymentBadge({ grand_total: 1000, paid_amount: 1000, payment_state: { key: 'paid' } }),
    { label: 'Paid', theme: 'green' },
  )
  assert.deepEqual(
    deriveOrderPaymentBadge({ grand_total: 1000, paid_amount: 0, is_cod: true, payment_state: { key: 'cod' } }),
    { label: 'Cash on delivery', theme: 'amber' },
  )
  assert.deepEqual(
    deriveOrderPaymentBadge({ grand_total: 1000, paid_amount: 0, is_cod: false, payment_state: { key: 'pending' } }),
    { label: 'Payment pending', theme: 'amber' },
  )
  assert.equal(
    deriveOrderPaymentBadge({ state: { key: 'cancelled' }, payment_state: { key: 'not_charged' } }),
    null,
  )
  assert.deepEqual(
    deriveOrderPaymentBadge({ grand_total: 1000, paid_amount: 300, is_cod: true, payment_state: { key: 'partially_paid' } }),
    { label: 'Partly paid', theme: 'amber' },
  )
  assert.equal(orderDueAmount({ grand_total: 500, paid_amount: 200 }), 300)
})

test('split COD packages reserve item shares and final package collects remaining balance', async () => {
  const { packageCodAmount } = await import('../../src/components/order/fulfilmentView.js')
  const first = { id: 'one', status: 'fulfilled', lines: [{ amount: 300 }] }
  const second = { id: 'two', status: 'fulfilled', lines: [{ amount: 700 }] }
  const order = { grand_total: 1100, total: 1000, paid_amount: 0, packages: [first, second] }
  assert.deepEqual(packageCodAmount(order, first), { amount: 330, split: true })
  assert.deepEqual(packageCodAmount(order, second), { amount: 770, split: true })
  first.status = 'delivered'
  order.paid_amount = 330
  assert.deepEqual(packageCodAmount(order, second), { amount: 770, split: false })
})

test('COD shares stay stable after full or partial earlier collection', async () => {
  const { packageCodAmount } = await import('../../src/components/order/fulfilmentView.js')
  const packages = [300, 300, 400].map((amount) => ({ status: 'fulfilled', lines: [{ amount }] }))
  const order = { grand_total: 1000, total: 1000, paid_amount: 0, packages, unfulfilled_lines: [] }
  assert.deepEqual(packages.map((pkg) => packageCodAmount(order, pkg).amount), [300, 300, 400])
  packages[0].status = 'delivered'
  order.paid_amount = 300
  assert.equal(packageCodAmount(order, packages[1]).amount, 300)
  assert.equal(packageCodAmount(order, packages[2]).amount, 400)
  order.paid_amount = 200
  assert.equal(packageCodAmount(order, packages[1]).amount, 300)
  packages[1].status = 'delivered'
  order.paid_amount = 500
  assert.deepEqual(packageCodAmount(order, packages[2]), { amount: 500, split: false })
})

test('cash collection follows the final invoice balance, including rounding', () => {
  const order = { grand_total: 1239.1, payable_total: 1239, paid_amount: 0 }
  assert.equal(orderDueAmount(order), 1239)
  assert.equal(orderDueAmount({ ...order, paid_amount: 1239, amount_due: 0 }), 0)
  assert.equal(orderDueAmount({ ...order, amount_due: 499 }), 499)
})

test('delivery and subsequent payments reject invalid amounts and allow partial collection', () => {
  for (const amount of ['', '0', '-1', '999', 'NaN']) assert.ok(collectionError(amount, 998, String))
  for (const amount of ['499', '998']) assert.equal(collectionError(amount, 998, String), '')
})

test('deriveOrderFulfilmentStatus uses the server wording for an order with nothing to ship', () => {
  const order = {
    needs_shipping: false,
    state: { key: 'gift_card_scheduled', label: 'Scheduled' },
    packages: [],
    unfulfilled_lines: [],
  }
  const status = deriveOrderFulfilmentStatus(order)
  assert.deepEqual([status.label(), status.theme], ['Scheduled', 'blue'])
  assert.equal(deriveOrderFulfilmentStatus({ ...order, state: { key: 'cancelled' } }).label(), 'Cancelled')
})

test('pickup orders read as prepare, ready, and picked up, and drop courier choices', () => {
  const pickup = { is_store_pickup: true, state: { key: 'to_fulfil' }, packages: [], unfulfilled_lines: [{ qty: 2 }] }
  const label = (order) => deriveOrderFulfilmentStatus({ ...pickup, ...order }).label()
  assert.equal(label({}), 'To prepare')
  assert.equal(label({ packages: [{ status: 'fulfilled' }] }), 'Partly ready')
  assert.equal(label({ packages: [{ status: 'fulfilled' }], unfulfilled_lines: [] }), 'Ready for pickup')
  assert.equal(label({ packages: [{ status: 'delivered' }], unfulfilled_lines: [] }), 'Picked up')
  assert.equal(label({ state: { key: 'cancelled' } }), 'Cancelled')
  const unpaid = { is_cod: true, payment_state: { key: 'cod' } }
  assert.equal(deriveOrderPaymentBadge({ ...pickup, ...unpaid }).label, 'Pay at pickup')
  assert.equal(deriveOrderPaymentBadge(unpaid).label, 'Cash on delivery')
  assert.ok(!holdReasonsFor(pickup).some((reason) => /address|courier/i.test(reason)))
  assert.ok(holdReasonsFor({}).includes('Address needs checking'))
  assert.ok(!paymentMethodsFor(pickup).includes('Courier remittance'))
  assert.ok(paymentMethodsFor({}).includes('Courier remittance'))
})
