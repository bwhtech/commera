import assert from 'node:assert/strict'
import { test } from 'node:test'
import { isPlainPayment } from '../../src/components/order/orderView.js'

test('paid, cash on delivery and not charged read as text; anything to look at is a badge', () => {
  assert.equal(isPlainPayment({ key: 'paid' }), true)
  assert.equal(isPlainPayment({ key: 'cod' }), true)
  assert.equal(isPlainPayment({ key: 'pending' }), false)
  assert.equal(isPlainPayment({ key: 'not_charged' }), true)
  assert.equal(isPlainPayment({ key: 'refunded' }), false)
})
