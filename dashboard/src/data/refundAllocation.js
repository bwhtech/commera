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

export function isMixedPurchasedGiftCardOrder(status) {
  return Boolean(status?.is_mixed_order && (status?.purchased_gift_cards?.length ?? 0) > 0)
}

export function computeEffectiveRefundCap(state, status) {
  const precision = status?.precision ?? 2
  const totalCap = totalRefundableOf(status)
  if (!isMixedPurchasedGiftCardOrder(status)) return totalCap
  const selected = new Set(state?.selectedPurchasedGiftCardItems ?? [])
  const nonGiftCardCap = roundAmount(status?.non_gift_card_refundable ?? 0, precision)
  const selectedGiftCardTotal = (status?.purchased_gift_cards ?? []).reduce(
    (sum, item) =>
      selected.has(item.sales_order_item) ? roundAmount(sum + Number(item.amount ?? 0), precision) : sum,
    0,
  )
  return Math.min(totalCap, roundAmount(nonGiftCardCap + selectedGiftCardTotal, precision))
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

export function setPurchasedGiftCardItemIncluded(state, status, salesOrderItem, included) {
  const current = new Set(state.selectedPurchasedGiftCardItems ?? [])
  if (included) current.add(salesOrderItem)
  else current.delete(salesOrderItem)
  state.selectedPurchasedGiftCardItems = [...current]
  return applyFullRefund(state, status)
}

export function createRefundAllocation(status) {
  const defaultSelected = isMixedPurchasedGiftCardOrder(status)
    ? (status.purchased_gift_cards ?? [])
        .filter((item) => !item.is_used)
        .map((item) => item.sales_order_item)
    : []
  const state = {
    mode: 'tenders',
    gatewayAmount: '0',
    giftCardAmounts: {},
    giftCardRefundAmount: '0',
    selectedPurchasedGiftCardItems: defaultSelected,
  }
  return applyFullRefund(state, status)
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
  const isMixedPurchased = isMixedPurchasedGiftCardOrder(status)
  const errors = { gateway: '', giftCards: {}, giftCardRefund: '', total: '' }

  if (state.mode === 'gift_card') {
    const parsed = parseInputAmount(state.giftCardRefundAmount, precision)
    const plannedTotal = parsed.valid ? parsed.value : 0
    if (!parsed.valid || parsed.value <= 0) {
      errors.giftCardRefund = __('Enter an amount greater than zero.')
    } else if (parsed.value > effectiveCap) {
      errors.giftCardRefund = isMixedPurchased && effectiveCap < totalCap
        ? __('Exceeds the refundable amount for the selected items.')
        : __('Cannot exceed the refundable balance.')
    }
    return {
      isSplitOrder,
      isMixedPurchased,
      hasGatewayTender,
      hasGiftCardTenders,
      gatewayCap,
      totalCap,
      effectiveCap,
      gatewayTotal: 0,
      giftCardsTotal: 0,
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
      errors.gateway = __('Exceeds the refundable gateway amount.')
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
  if (plannedTotal <= 0) {
    errors.total = __('Enter a refund amount greater than zero.')
  } else if (plannedTotal > effectiveCap) {
    errors.total = isMixedPurchased && effectiveCap < totalCap
      ? __('Exceeds the refundable amount for the selected items.')
      : __('Combined refund exceeds the remaining refundable balance.')
  }

  const hasCardError = Object.keys(errors.giftCards).length > 0
  const valid = !errors.gateway && !hasCardError && !errors.total

  return {
    isSplitOrder,
    isMixedPurchased,
    hasGatewayTender,
    hasGiftCardTenders,
    gatewayCap,
    totalCap,
    effectiveCap,
    gatewayTotal,
    giftCardsTotal,
    plannedTotal,
    remainingRefundable: Math.max(0, roundAmount(effectiveCap - plannedTotal, precision)),
    errors,
    valid,
  }
}

export function buildRefundPayload(orderId, state, status) {
  const precision = status?.precision ?? 2
  const summary = computeRefundSummary(state, status)
  const mixedItems = summary.isMixedPurchased
    ? { sales_order_items: JSON.stringify(state.selectedPurchasedGiftCardItems ?? []) }
    : {}

  if (state.mode === 'gift_card') {
    return {
      order_id: orderId,
      amount: summary.plannedTotal,
      expected_version: status.version,
      refund_as_gift_card: 1,
      ...mixedItems,
    }
  }

  const payload = {
    order_id: orderId,
    amount: summary.plannedTotal,
    expected_version: status.version,
    refund_as_gift_card: 0,
    ...mixedItems,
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
