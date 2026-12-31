import { moneyIn } from './format.js'
import { compactMaskedCode } from './giftCards.js'
import { __ } from './translation.js'

function roundAmount(value, precision = 2) {
  const factor = 10 ** Math.max(0, Number(precision ?? 2))
  return Math.round((Number(value) || 0) * factor) / factor
}

function parseInputAmount(raw, precision = 2) {
  if (raw === '' || raw === null || raw === undefined) return { value: 0, valid: true }
  const parsed = Number(raw)
  if (!Number.isFinite(parsed)) return { value: NaN, valid: false }
  return { value: roundAmount(parsed, precision), valid: true }
}

function formatInputValue(amount, precision = 2) {
  const rounded = roundAmount(amount, precision)
  return String(rounded)
}

export function totalRefundableOf(status) {
  const precision = status?.precision ?? 2
  return roundAmount(status?.total_refundable ?? status?.refundable_amount ?? 0, precision)
}

export function gatewayRefundableOf(status) {
  const precision = status?.precision ?? 2
  const fallback = (status?.gift_cards ?? []).length ? 0 : totalRefundableOf(status)
  return roundAmount(status?.gateway_refundable ?? fallback, precision)
}

// What the original payment methods can take back. An expired gift card's share is in the total but not here.
function tenderRefundableOf(status) {
  const precision = status?.precision ?? 2
  return (status?.gift_cards ?? []).reduce(
    (sum, card) => roundAmount(sum + Number(card.refundable ?? 0), precision),
    gatewayRefundableOf(status),
  )
}

function hasPurchasedGiftCards(status) {
  return (status?.purchased_gift_cards?.length ?? 0) > 0
}

export function canRefundAsGiftCard(status) {
  return Boolean(status?.gift_cards_enabled)
}

function selectedPurchasedItems(state, status) {
  const selected = new Set(state?.selectedPurchasedGiftCardItems ?? [])
  return (status?.purchased_gift_cards ?? []).filter((item) => selected.has(item.sales_order_item))
}

function selectedGiftCardTotalOf(state, status) {
  const precision = status?.precision ?? 2
  return selectedPurchasedItems(state, status).reduce(
    (sum, item) => roundAmount(sum + Number(item.amount ?? 0), precision),
    0,
  )
}

export function computeEffectiveRefundCap(state, status) {
  const precision = status?.precision ?? 2
  const totalCap = totalRefundableOf(status)
  if (!hasPurchasedGiftCards(status)) return totalCap
  const nonGiftCardCap = roundAmount(status?.non_gift_card_refundable ?? 0, precision)
  return Math.min(totalCap, roundAmount(nonGiftCardCap + selectedGiftCardTotalOf(state, status), precision))
}

function allocateAmountToTenders(state, status, targetAmount) {
  const precision = status?.precision ?? 2
  let remaining = roundAmount(Math.max(0, targetAmount), precision)
  const gatewayCap = gatewayRefundableOf(status)
  const gatewayShare = Math.min(remaining, gatewayCap)
  state.gatewayAmount = formatInputValue(gatewayShare, precision)
  remaining = roundAmount(remaining - gatewayShare, precision)

  const giftCardAmounts = {}
  for (const card of status?.gift_cards ?? []) {
    const cap = roundAmount(card.refundable ?? 0, precision)
    const share = Math.min(remaining, cap)
    giftCardAmounts[card.gift_card] = formatInputValue(share, precision)
    remaining = roundAmount(remaining - share, precision)
  }
  state.giftCardAmounts = giftCardAmounts
  state.giftCardRefundAmount = formatInputValue(Math.max(0, targetAmount), precision)
  return state
}

export function applyFullRefund(state, status) {
  const effectiveCap = computeEffectiveRefundCap(state, status)
  return allocateAmountToTenders(state, status, effectiveCap)
}

export function returnedRefundableOf(status) {
  return roundAmount(status?.returned_refundable ?? 0, status?.precision ?? 2)
}

// Returned items not refunded yet, plus any purchased gift cards selected here. Otherwise all that is left.
function applySuggestedRefund(state, status) {
  const returned = returnedRefundableOf(status)
  if (returned <= 0) return applyFullRefund(state, status)
  const suggested = returned + selectedGiftCardTotalOf(state, status)
  return allocateAmountToTenders(state, status, Math.min(suggested, computeEffectiveRefundCap(state, status)))
}

export function setPurchasedGiftCardItemIncluded(state, status, salesOrderItem, included) {
  const current = new Set(state.selectedPurchasedGiftCardItems ?? [])
  if (included) current.add(salesOrderItem)
  else current.delete(salesOrderItem)
  state.selectedPurchasedGiftCardItems = [...current]
  return applySuggestedRefund(state, status)
}

export function createRefundAllocation(status) {
  const state = {
    mode: 'tenders',
    gatewayAmount: '0',
    giftCardAmounts: {},
    giftCardRefundAmount: '0',
    // Selecting a card disables it for good, so the merchant must opt in to each one.
    selectedPurchasedGiftCardItems: [],
  }
  if (tenderRefundableOf(status) <= 0 && totalRefundableOf(status) > 0 && canRefundAsGiftCard(status)) {
    state.mode = 'gift_card'
  }
  return applySuggestedRefund(state, status)
}

// Limits that apply to the whole refund, however it is split across tenders.
function refundTotalError(plannedTotal, { status, asGiftCard, totalCap, effectiveCap, tenderCap, minimumTotal }) {
  if (hasPurchasedGiftCards(status) && effectiveCap <= 0) {
    return status.purchased_gift_cards.every((item) => item.is_used)
      ? __('The purchased gift cards are already used, so they cannot be refunded.')
      : __('Select at least one purchased gift card to refund.')
  }
  if (!asGiftCard && tenderCap <= 0 && effectiveCap > 0) {
    return __('The gift card used to pay has expired. Refund this order as a new gift card instead.')
  }
  if (plannedTotal <= 0) return __('Enter a refund amount greater than zero.')
  if (plannedTotal > effectiveCap) {
    if (effectiveCap < totalCap) return __('Exceeds the refundable amount for the selected items.')
    return asGiftCard
      ? __('Cannot exceed the refundable balance.')
      : __('Combined refund exceeds the remaining refundable balance.')
  }
  if (plannedTotal < minimumTotal) {
    return __('Refund at least {0} to cover the purchased gift cards that this refund disables.', [
      moneyIn(minimumTotal, status.currency, status.precision),
    ])
  }
  return ''
}

export function computeRefundSummary(state, status) {
  const precision = status?.precision ?? 2
  const totalCap = totalRefundableOf(status)
  const effectiveCap = computeEffectiveRefundCap(state, status)
  const gatewayCap = gatewayRefundableOf(status)
  const giftCards = status?.gift_cards ?? []
  const hasGatewayTender = gatewayCap > 0
  const hasGiftCardTenders = giftCards.length > 0
  const isSplitOrder = hasGatewayTender && hasGiftCardTenders
  const selectedGiftCardTotal = selectedGiftCardTotalOf(state, status)
  const tenderCap = Math.min(effectiveCap, tenderRefundableOf(status))
  const limits = {
    status,
    asGiftCard: state.mode === 'gift_card',
    totalCap,
    effectiveCap,
    tenderCap,
    // Earlier refunds may leave less than the cards cost, so refunding all that is left stays allowed.
    minimumTotal: Math.min(selectedGiftCardTotal, totalCap),
  }
  const shared = {
    isSplitOrder,
    hasPurchasedGiftCards: hasPurchasedGiftCards(status),
    hasGatewayTender,
    hasGiftCardTenders,
    gatewayCap,
    totalCap,
    effectiveCap,
    tenderCap,
    reissueOnlyAmount: roundAmount(effectiveCap - tenderCap, precision),
    selectedGiftCardTotal,
    giftCardCodesToDisable: selectedPurchasedItems(state, status).flatMap((item) =>
      (item.cards ?? []).map(compactMaskedCode),
    ),
  }
  const errors = { gateway: '', giftCards: {}, giftCardRefund: '', total: '' }

  if (state.mode === 'gift_card') {
    const parsed = parseInputAmount(state.giftCardRefundAmount, precision)
    const plannedTotal = parsed.valid ? parsed.value : 0
    errors.giftCardRefund = refundTotalError(plannedTotal, limits)
    return {
      ...shared,
      gatewayTotal: 0,
      giftCardsTotal: 0,
      manualRefundAmount: 0,
      plannedTotal,
      remainingRefundable: Math.max(0, roundAmount(effectiveCap - plannedTotal, precision)),
      errors,
      valid: !errors.giftCardRefund,
    }
  }

  let gatewayTotal = 0
  if (hasGatewayTender) {
    const parsed = parseInputAmount(state.gatewayAmount, precision)
    if (!parsed.valid || parsed.value < 0) {
      errors.gateway = __('Enter a valid non-negative amount.')
    } else if (parsed.value > gatewayCap) {
      errors.gateway = hasGiftCardTenders
        ? __('Exceeds the refundable gateway amount.')
        : __('Cannot exceed the refundable balance.')
    } else {
      gatewayTotal = parsed.value
    }
  }

  let giftCardsTotal = 0
  for (const card of giftCards) {
    const cap = roundAmount(card.refundable ?? 0, precision)
    const raw = state.giftCardAmounts?.[card.gift_card] ?? '0'
    const parsed = parseInputAmount(raw, precision)
    if (!parsed.valid || parsed.value < 0) {
      errors.giftCards[card.gift_card] = __('Enter a valid non-negative amount.')
    } else if (parsed.value > cap) {
      errors.giftCards[card.gift_card] = __('Exceeds the refundable amount on this card.')
    } else {
      giftCardsTotal = roundAmount(giftCardsTotal + parsed.value, precision)
    }
  }

  const plannedTotal = roundAmount(gatewayTotal + giftCardsTotal, precision)
  errors.total = refundTotalError(plannedTotal, limits)

  const hasCardError = Object.keys(errors.giftCards).length > 0
  const valid = !errors.gateway && !hasCardError && !errors.total

  return {
    ...shared,
    gatewayTotal,
    giftCardsTotal,
    // This portion is only recorded: no gateway sends it to the customer.
    manualRefundAmount: status?.manual ? gatewayTotal : 0,
    plannedTotal,
    remainingRefundable: Math.max(0, roundAmount(effectiveCap - plannedTotal, precision)),
    errors,
    valid,
  }
}

export function buildRefundPayload(orderId, state, status) {
  const precision = status?.precision ?? 2
  const summary = computeRefundSummary(state, status)
  const purchasedItems = summary.hasPurchasedGiftCards
    ? { sales_order_items: JSON.stringify(state.selectedPurchasedGiftCardItems ?? []) }
    : {}

  if (state.mode === 'gift_card') {
    return {
      order_id: orderId,
      amount: summary.plannedTotal,
      expected_version: status.version,
      refund_as_gift_card: 1,
      ...purchasedItems,
    }
  }

  const payload = {
    order_id: orderId,
    amount: summary.plannedTotal,
    expected_version: status.version,
    refund_as_gift_card: 0,
    ...purchasedItems,
  }

  if (summary.hasGiftCardTenders) {
    if (summary.hasGatewayTender) {
      payload.gateway_amount = summary.gatewayTotal
    }
    const allocations = (status?.gift_cards ?? [])
      .map((card) => ({
        gift_card: card.gift_card,
        amount: roundAmount(Number(state.giftCardAmounts?.[card.gift_card] ?? 0), precision),
      }))
      .filter((entry) => entry.amount > 0)
    payload.gift_card_allocations = JSON.stringify(allocations)
  }

  return payload
}
