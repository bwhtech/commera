import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  applyFullRefund,
  buildRefundPayload,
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

test('mixed order with purchased gift cards lets staff uncheck gift cards for partial physical refund', () => {
  const status = {
    version: 'v6',
    currency: 'USD',
    precision: 2,
    refundable_amount: 150,
    total_refundable: 150,
    gateway_refundable: 150,
    gift_cards: [],
    is_mixed_order: true,
    non_gift_card_refundable: 50,
    purchased_gift_cards: [
      {
        sales_order_item: 'SOI-GC-1',
        title: 'Gift Card $100',
        amount: 100,
        is_used: false,
        cards: [{ gift_card: 'GC-1', masked_code: '•••• 7K9P' }],
      },
    ],
  }
  const state = createRefundAllocation(status)
  assert.deepEqual(state.selectedPurchasedGiftCardItems, ['SOI-GC-1'])
  assert.equal(computeRefundSummary(state, status).effectiveCap, 150)

  // Unchecking the purchased gift card lowers cap to physical items ($50) and sends sales_order_items=[].
  setPurchasedGiftCardItemIncluded(state, status, 'SOI-GC-1', false)
  const summary = computeRefundSummary(state, status)
  assert.equal(summary.effectiveCap, 50)
  assert.equal(summary.plannedTotal, 50)
  assert.equal(summary.valid, true)

  const payload = buildRefundPayload('ORD-0006', state, status)
  assert.equal(payload.amount, 50)
  assert.deepEqual(JSON.parse(payload.sales_order_items), [])

  // Exceeding physical cap without selecting the gift card fails validation.
  state.gatewayAmount = '80'
  const overCap = computeRefundSummary(state, status)
  assert.equal(overCap.valid, false)
  assert.ok(overCap.errors.total)
})
