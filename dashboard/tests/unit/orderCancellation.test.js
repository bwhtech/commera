import assert from 'node:assert/strict'
import { test } from 'node:test'
import { describeCancellation } from '../../src/data/orderCancellation.js'

const describe = (changes) =>
  describeCancellation(
    { fully_refunded: false, gateway_refund: 0, manual_refund: 0, gift_card_refund: 0, ...changes },
    (amount) => `USD ${amount}`,
  )

test('an unpaid order promises no refund', () => {
  assert.equal(describe({}), 'This cannot be undone. No payment has been collected for this order.')
})

test('an order already refunded in full promises no second refund', () => {
  const message = describe({ fully_refunded: true })
  assert.match(message, /already refunded in full/)
  assert.doesNotMatch(message, /will be refunded|will go back|No payment/)
})

test('each part of a split payment is named with its own amount', () => {
  assert.equal(
    describe({ gateway_refund: 60, gift_card_refund: 40 }),
    'This cannot be undone. USD 60 will be refunded to the original payment method. USD 40 will go back to the gift card balance.',
  )
})

test('a payment recorded by hand is never described as sent', () => {
  const message = describe({ manual_refund: 75 })
  assert.match(message, /Return USD 75 to the customer yourself first/)
  assert.doesNotMatch(message, /original payment method/)
})

test('gift cards bought in the order are named as disabled', () => {
  assert.match(describe({ gateway_refund: 50, disables_gift_cards: true }), /bought in this order will be disabled/)
})
