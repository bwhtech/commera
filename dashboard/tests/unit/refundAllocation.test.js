import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  applyFullRefund,
  buildRefundPayload,
  canRefundAsGiftCard,
  computeRefundSummary,
  createRefundAllocation,
  setPurchasedGiftCardItemIncluded,
} from '../../src/data/refundAllocation.js'

test('single gateway order initializes to full gateway refund and submits simple payload', () => {
  const status = {
    version: 'v1',
    currency: 'INR',
    precision: 2,
    refundable_amount: 1200,
    total_refundable: 1200,
    gateway_refundable: 1200,
    gift_cards: [],
    manual: false,
  }
  const state = createRefundAllocation(status)
  const summary = computeRefundSummary(state, status)

  assert.equal(summary.isSplitOrder, false)
  assert.equal(summary.hasGiftCardTenders, false)
  assert.equal(summary.plannedTotal, 1200)
  assert.equal(summary.valid, true)

  const payload = buildRefundPayload('ORD-0001', state, status)
  assert.deepEqual(payload, {
    order_id: 'ORD-0001',
    amount: 1200,
    expected_version: 'v1',
    refund_as_gift_card: 0,
  })
})

test('a single payment order opens at the returned value and accepts any amount up to what is left', () => {
  const status = {
    version: 'v1',
    currency: 'INR',
    precision: 2,
    total_refundable: 1749,
    gateway_refundable: 1749,
    returned_refundable: 450,
    gift_cards: [],
    manual: true,
  }
  const state = createRefundAllocation(status)
  assert.equal(state.gatewayAmount, '450')
  assert.equal(computeRefundSummary(state, status).manualRefundAmount, 450)
  assert.equal(buildRefundPayload('ORD-0001', state, status).amount, 450)

  state.gatewayAmount = '1749'
  assert.equal(computeRefundSummary(state, status).valid, true)
  for (const [amount, field] of [['1749.01', 'gateway'], ['-1', 'gateway'], ['0', 'total'], ['', 'total']]) {
    state.gatewayAmount = amount
    const summary = computeRefundSummary(state, status)
    assert.equal(summary.valid, false, amount)
    assert.ok(summary.errors[field], amount)
  }
})

test('the returned value goes to the gateway first, then the gift cards, and grows with a selected gift card', () => {
  const status = {
    version: 'v1',
    currency: 'USD',
    precision: 2,
    total_refundable: 300,
    gateway_refundable: 60,
    returned_refundable: 100,
    non_gift_card_refundable: 200,
    gift_cards: [{ gift_card: 'GC-001', refundable: 240 }],
    purchased_gift_cards: [{ sales_order_item: 'line-1', amount: 100, cards: [] }],
  }
  const state = createRefundAllocation(status)
  assert.equal(state.gatewayAmount, '60')
  assert.equal(state.giftCardAmounts['GC-001'], '40')
  assert.equal(state.giftCardRefundAmount, '100')

  setPurchasedGiftCardItemIncluded(state, status, 'line-1', true)
  assert.equal(computeRefundSummary(state, status).plannedTotal, 200)
  applyFullRefund(state, status)
  assert.equal(computeRefundSummary(state, status).plannedTotal, 300)
})

test('split-tender order allocates gateway first then gift cards up to total_refundable cap', () => {
  const status = {
    version: 'v2',
    currency: 'USD',
    precision: 2,
    refundable_amount: 150,
    total_refundable: 150,
    gateway_refundable: 100,
    gift_cards: [
      { gift_card: 'GC-001', masked_code: '•••• •••• •••• 7K9P', refundable: 35, captured: 35, refunded: 0 },
      { gift_card: 'GC-002', masked_code: '•••• •••• •••• 3V2N', refundable: 25, captured: 25, refunded: 0 },
    ],
    manual: false,
  }
  const state = createRefundAllocation(status)
  // Gateway gets 100, GC-001 gets 35, GC-002 gets remaining 15 (capped by total_refundable=150).
  assert.equal(state.gatewayAmount, '100')
  assert.equal(state.giftCardAmounts['GC-001'], '35')
  assert.equal(state.giftCardAmounts['GC-002'], '15')

  const summary = computeRefundSummary(state, status)
  assert.equal(summary.isSplitOrder, true)
  assert.equal(summary.gatewayTotal, 100)
  assert.equal(summary.giftCardsTotal, 50)
  assert.equal(summary.plannedTotal, 150)
  assert.equal(summary.valid, true)

  const payload = buildRefundPayload('ORD-0002', state, status)
  assert.equal(payload.order_id, 'ORD-0002')
  assert.equal(payload.amount, 150)
  assert.equal(payload.expected_version, 'v2')
  assert.equal(payload.gateway_amount, 100)
  assert.equal(payload.refund_as_gift_card, 0)
  assert.deepEqual(JSON.parse(payload.gift_card_allocations), [
    { gift_card: 'GC-001', amount: 35 },
    { gift_card: 'GC-002', amount: 15 },
  ])
})

test('split-tender validation catches negative, over-cap tender, over-total, and zero allocations', () => {
  const status = {
    version: 'v3',
    currency: 'USD',
    precision: 2,
    refundable_amount: 80,
    total_refundable: 80,
    gateway_refundable: 60,
    gift_cards: [
      { gift_card: 'GC-001', masked_code: '•••• 7K9P', refundable: 40, captured: 40, refunded: 0 },
      { gift_card: 'GC-DISABLED', masked_code: '•••• 9Z9Z', refundable: 0, captured: 20, refunded: 0 },
    ],
  }
  const state = createRefundAllocation(status)

  // Exceeding per-tender cap on gateway
  state.gatewayAmount = '65'
  state.giftCardAmounts['GC-001'] = '0'
  let summary = computeRefundSummary(state, status)
  assert.equal(summary.valid, false)
  assert.ok(summary.errors.gateway)

  // Valid individual caps, but combined exceeds total_refundable (60 + 30 = 90 > 80)
  state.gatewayAmount = '60'
  state.giftCardAmounts['GC-001'] = '30'
  summary = computeRefundSummary(state, status)
  assert.equal(summary.valid, false)
  assert.ok(summary.errors.total)

  // All zero is invalid
  state.gatewayAmount = '0'
  state.giftCardAmounts['GC-001'] = '0'
  summary = computeRefundSummary(state, status)
  assert.equal(summary.valid, false)
  assert.ok(summary.errors.total)

  // Resetting to full refund restores valid max allocation
  applyFullRefund(state, status)
  summary = computeRefundSummary(state, status)
  assert.equal(summary.valid, true)
  assert.equal(summary.plannedTotal, 80)
  assert.equal(state.gatewayAmount, '60')
  assert.equal(state.giftCardAmounts['GC-001'], '20')
  assert.equal(state.giftCardAmounts['GC-DISABLED'], '0')
})

test('refund as new gift card mode omits tender fields and enforces total cap', () => {
  const status = {
    version: 'v4',
    currency: 'INR',
    precision: 2,
    refundable_amount: 500,
    total_refundable: 500,
    gateway_refundable: 300,
    gift_cards: [{ gift_card: 'GC-001', masked_code: '•••• 7K9P', refundable: 200 }],
  }
  const state = createRefundAllocation(status)
  state.mode = 'gift_card'
  state.giftCardRefundAmount = '250.5'

  const summary = computeRefundSummary(state, status)
  assert.equal(summary.valid, true)
  assert.equal(summary.plannedTotal, 250.5)

  const payload = buildRefundPayload('ORD-0004', state, status)
  assert.deepEqual(payload, {
    order_id: 'ORD-0004',
    amount: 250.5,
    expected_version: 'v4',
    refund_as_gift_card: 1,
  })
  assert.equal('gateway_amount' in payload, false)
  assert.equal('gift_card_allocations' in payload, false)

  // Exceeding total_refundable fails validation
  state.giftCardRefundAmount = '550'
  const invalid = computeRefundSummary(state, status)
  assert.equal(invalid.valid, false)
  assert.ok(invalid.errors.giftCardRefund)
})

test('gift-card-only order omits gateway_amount and sends only positive gift card allocations', () => {
  const status = {
    version: 'v5',
    currency: 'INR',
    precision: 2,
    refundable_amount: 400,
    total_refundable: 400,
    gateway_refundable: 0,
    gift_cards: [
      { gift_card: 'GC-A', masked_code: '•••• 1111', refundable: 250 },
      { gift_card: 'GC-B', masked_code: '•••• 2222', refundable: 150 },
    ],
  }
  const state = createRefundAllocation(status)
  state.giftCardAmounts['GC-B'] = '0'

  const payload = buildRefundPayload('ORD-0005', state, status)
  assert.equal('gateway_amount' in payload, false)
  assert.equal(payload.amount, 250)
  assert.deepEqual(JSON.parse(payload.gift_card_allocations), [{ gift_card: 'GC-A', amount: 250 }])
})

const purchasedCard = (item, amount, lastFour, extra = {}) => ({
  sales_order_item: item,
  title: `Gift Card ${amount}`,
  amount,
  is_used: false,
  cards: [{ gift_card: `GC-${lastFour}`, masked_code: `•••• •••• •••• ${lastFour}` }],
  ...extra,
})

const mixedStatus = (extra = {}) => ({
  version: 'v6',
  currency: 'USD',
  precision: 2,
  refundable_amount: 150,
  total_refundable: 150,
  gateway_refundable: 150,
  gift_cards: [],
  is_mixed_order: true,
  non_gift_card_refundable: 50,
  purchased_gift_cards: [purchasedCard('SOI-GC-1', 100, '7K9P')],
  ...extra,
})

test('a mixed order starts with no purchased gift card selected and refunds only the other items', () => {
  const status = mixedStatus()
  const state = createRefundAllocation(status)
  assert.deepEqual(state.selectedPurchasedGiftCardItems, [])

  const summary = computeRefundSummary(state, status)
  assert.equal(summary.effectiveCap, 50)
  assert.equal(summary.plannedTotal, 50)
  assert.equal(summary.valid, true)
  assert.deepEqual(summary.giftCardCodesToDisable, [])

  const payload = buildRefundPayload('ORD-0006', state, status)
  assert.equal(payload.amount, 50)
  assert.deepEqual(JSON.parse(payload.sales_order_items), [])

  // Exceeding the cap of the other items without selecting the gift card fails validation.
  state.gatewayAmount = '80'
  assert.equal(computeRefundSummary(state, status).errors.total, 'Exceeds the refundable amount for the selected items.')
})

test('selecting a purchased gift card raises the cap, names its code, and sends its order line', () => {
  const status = mixedStatus()
  const state = createRefundAllocation(status)
  setPurchasedGiftCardItemIncluded(state, status, 'SOI-GC-1', true)

  const summary = computeRefundSummary(state, status)
  assert.equal(summary.effectiveCap, 150)
  assert.equal(summary.plannedTotal, 150)
  assert.equal(summary.selectedGiftCardTotal, 100)
  assert.deepEqual(summary.giftCardCodesToDisable, ['•••• 7K9P'])
  assert.equal(summary.valid, true)
  assert.deepEqual(JSON.parse(buildRefundPayload('ORD-0006', state, status).sales_order_items), ['SOI-GC-1'])

  setPurchasedGiftCardItemIncluded(state, status, 'SOI-GC-1', false)
  assert.equal(computeRefundSummary(state, status).effectiveCap, 50)
})

test('a refund below the paid value of the selected gift cards is refused in both refund modes', () => {
  const status = mixedStatus({ gift_cards_enabled: true })
  const state = createRefundAllocation(status)
  setPurchasedGiftCardItemIncluded(state, status, 'SOI-GC-1', true)
  const tooLow = /^Refund at least .*100 to cover the purchased gift cards that this refund disables\.$/

  state.gatewayAmount = '99.99'
  assert.match(computeRefundSummary(state, status).errors.total, tooLow)
  assert.equal(computeRefundSummary(state, status).valid, false)
  state.gatewayAmount = '100'
  assert.equal(computeRefundSummary(state, status).valid, true)

  state.mode = 'gift_card'
  state.giftCardRefundAmount = '1'
  assert.match(computeRefundSummary(state, status).errors.giftCardRefund, tooLow)
  assert.equal(computeRefundSummary(state, status).valid, false)
  state.giftCardRefundAmount = '100'
  assert.equal(computeRefundSummary(state, status).valid, true)
})

test('after an earlier partial refund, refunding all that is left covers a gift card that cost more', () => {
  const status = mixedStatus({
    gift_cards_enabled: true,
    refundable_amount: 70,
    total_refundable: 70,
    gateway_refundable: 70,
    non_gift_card_refundable: 0,
  })
  const state = createRefundAllocation(status)
  setPurchasedGiftCardItemIncluded(state, status, 'SOI-GC-1', true)

  const summary = computeRefundSummary(state, status)
  assert.equal(summary.plannedTotal, 70)
  assert.equal(summary.valid, true)

  state.gatewayAmount = '69.99'
  assert.match(computeRefundSummary(state, status).errors.total, /^Refund at least .*70 to cover/)
  state.mode = 'gift_card'
  assert.equal(computeRefundSummary(state, status).valid, true)
})

const expiredTender = (extra = {}) => ({
  version: 'v8',
  currency: 'USD',
  precision: 2,
  refundable_amount: 100,
  total_refundable: 100,
  gateway_refundable: 60,
  gift_cards: [{ gift_card: 'GC-OLD', masked_code: '•••• 7K9P', refundable: 0, is_expired: true }],
  gift_cards_enabled: true,
  ...extra,
})

test('a split order with an expired card refunds the gateway part, or everything as a new gift card', () => {
  const status = expiredTender()
  const state = createRefundAllocation(status)
  assert.equal(state.mode, 'tenders')

  const summary = computeRefundSummary(state, status)
  assert.deepEqual([summary.plannedTotal, summary.tenderCap, summary.reissueOnlyAmount], [60, 60, 40])
  assert.equal(summary.valid, true)
  const payload = buildRefundPayload('ORD-0008', state, status)
  assert.equal(payload.gateway_amount, 60)
  assert.deepEqual(JSON.parse(payload.gift_card_allocations), [])

  state.mode = 'gift_card'
  assert.equal(computeRefundSummary(state, status).plannedTotal, 100)
  assert.equal(computeRefundSummary(state, status).valid, true)
})

test('an order paid only with an expired card opens on refund as a new gift card', () => {
  const status = expiredTender({ gateway_refundable: 0 })
  const state = createRefundAllocation(status)
  assert.equal(state.mode, 'gift_card')
  assert.equal(computeRefundSummary(state, status).valid, true)
  assert.equal(buildRefundPayload('ORD-0009', state, status).amount, 100)

  state.mode = 'tenders'
  const summary = computeRefundSummary(state, status)
  assert.equal(summary.valid, false)
  assert.equal(
    summary.errors.total,
    'The gift card used to pay has expired. Refund this order as a new gift card instead.',
  )
})

test('a gift-card-only order asks for a selection, then refunds only the selected line', () => {
  const status = mixedStatus({
    is_mixed_order: false,
    non_gift_card_refundable: 0,
    purchased_gift_cards: [purchasedCard('SOI-GC-1', 100, '7K9P'), purchasedCard('SOI-GC-2', 50, '3V2N')],
  })
  const state = createRefundAllocation(status)
  let summary = computeRefundSummary(state, status)
  assert.equal(summary.hasPurchasedGiftCards, true)
  assert.equal(summary.valid, false)
  assert.equal(summary.errors.total, 'Select at least one purchased gift card to refund.')

  setPurchasedGiftCardItemIncluded(state, status, 'SOI-GC-2', true)
  summary = computeRefundSummary(state, status)
  assert.equal(summary.plannedTotal, 50)
  assert.equal(summary.valid, true)
  assert.deepEqual(summary.giftCardCodesToDisable, ['•••• 3V2N'])
  assert.deepEqual(JSON.parse(buildRefundPayload('ORD-0007', state, status).sales_order_items), ['SOI-GC-2'])
})

test('a gift-card-only order whose cards are all used explains why it cannot be refunded', () => {
  const status = mixedStatus({
    is_mixed_order: false,
    non_gift_card_refundable: 0,
    purchased_gift_cards: [purchasedCard('SOI-GC-1', 150, '7K9P', { is_used: true })],
  })
  const summary = computeRefundSummary(createRefundAllocation(status), status)
  assert.equal(summary.valid, false)
  assert.equal(summary.errors.total, 'The purchased gift cards are already used, so they cannot be refunded.')
})

test('refund as a new gift card is offered only while gift cards are enabled', () => {
  assert.equal(canRefundAsGiftCard({ gift_cards_enabled: true }), true)
  assert.equal(canRefundAsGiftCard({ gift_cards_enabled: false }), false)
  assert.equal(canRefundAsGiftCard({}), false)
})

test('the manual portion counts only money that no gateway sends', () => {
  const split = {
    precision: 2,
    total_refundable: 150,
    gateway_refundable: 100,
    gift_cards: [{ gift_card: 'GC-001', masked_code: '•••• 7K9P', refundable: 50 }],
    manual: true,
  }
  const state = createRefundAllocation(split)
  assert.equal(computeRefundSummary(state, split).manualRefundAmount, 100)

  state.gatewayAmount = '0'
  assert.equal(computeRefundSummary(state, split).manualRefundAmount, 0)

  state.gatewayAmount = '100'
  assert.equal(computeRefundSummary(state, { ...split, manual: false }).manualRefundAmount, 0)

  state.mode = 'gift_card'
  assert.equal(computeRefundSummary(state, split).manualRefundAmount, 0)
})
