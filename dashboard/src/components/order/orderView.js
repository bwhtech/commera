import { __ } from '../../data/translation.js'

/**
 * The tabs with the size of each work queue in its label, once the list has counted them. An empty queue
 * shows no count, except under a search or filter (`keepZero`), where the tabs must not shift.
 */
export function labelTabs(tabs, counts, keepZero = false) {
  return tabs.map(({ label, value, counted }) => {
    const count = counts?.[value]
    const shown = counted && (count || (keepZero && count === 0))
    return { value, label: shown ? `${label} (${count})` : label }
  })
}

/** Clicking a column sorts by it; clicking it again turns the direction round. Names start a-z. */
export function nextSort(current, key) {
  if (current.key === key) return { key, direction: current.direction === 'asc' ? 'desc' : 'asc' }
  return { key, direction: key === 'customer' ? 'asc' : 'desc' }
}

/** Every order the server can sort by, for ListSortButton. The first is the default. */
export const SORT_CHOICES = [
  { key: 'date', direction: 'desc', label: __('Newest') },
  { key: 'date', direction: 'asc', label: __('Oldest') },
  { key: 'total', direction: 'desc', label: __('Total, high to low') },
  { key: 'total', direction: 'asc', label: __('Total, low to high') },
  { key: 'customer', direction: 'asc', label: __('Customer, A to Z') },
]

// Paid and cash on delivery are the normal case, and a cancelled order owes nothing: text, not badges.
const PLAIN_PAYMENT_INK = { paid: 'text-ink-gray-6', cod: 'text-ink-gray-6', not_charged: 'text-ink-gray-5' }

export const isPlainPayment = (state) => Boolean(PLAIN_PAYMENT_INK[state?.key])
export const plainPaymentInk = (state) => PLAIN_PAYMENT_INK[state?.key]

const unitsLeft = (item) => Math.max(item.qty - item.delivered_qty, 0)
const unitsSent = (item) => Math.min(item.delivered_qty, item.qty)

/** Units still to ship from the store; a supplier ships its own lines. */
export function unitsToShip(items) {
  return items.filter((item) => !item.delivered_by_supplier).reduce((sum, item) => sum + unitsLeft(item), 0)
}

// The part of a line in one group: its units and its share of the line's amount; `ordered_qty` keeps the whole.
const partOf = (item, qty) => ({
  ...item,
  qty,
  ordered_qty: item.qty,
  amount: item.qty ? (item.amount * qty) / item.qty : 0,
})

/**
 * A part-shipped order's lines as what is to ship and what went out. A line that went out in part is in
 * both, with the units each holds; its discounts stay with the units to ship.
 */
export function groupItems(items) {
  const toShip = items.filter((item) => unitsLeft(item) > 0).map((item) => partOf(item, unitsLeft(item)))
  const shipped = items
    .filter((item) => unitsSent(item) > 0)
    .map((item) => ({ ...partOf(item, unitsSent(item)), discounts: unitsLeft(item) ? [] : item.discounts }))
  const units = (rows) => rows.reduce((sum, row) => sum + row.qty, 0)
  return {
    split: toShip.length > 0 && shipped.length > 0,
    toShip,
    shipped,
    toShipUnits: units(toShip),
    shippedUnits: units(shipped),
  }
}

/** How far a partly shipped order got, in units, for the ladder; null for any other state. */
export function partShipped(order) {
  if (order.state?.key !== 'partly_fulfilled') return null
  const { shippedUnits, toShipUnits } = groupItems(order.items)
  return { shipped: shippedUnits, total: shippedUnits + toShipUnits }
}

const withMethod = (label, method) => (method ? `${label} · ${method}` : label)

/**
 * The money rows under an order's total: what was paid and how, any refund (dated by `at`) and what
 * is left, or what is still owed. A cancelled order that took no money owes nothing, so it has no rows.
 */
export function paymentRows(order) {
  const paid = order.paid_amount || 0
  if (paid > 0) return paidRows(order, paid)
  if (order.state.key === 'cancelled') return []
  if (order.payment_state.key === 'cod') {
    return [{ key: 'due', label: __('To collect on delivery'), amount: order.grand_total }]
  }
  return [{ key: 'due', label: withMethod(__('Payment pending'), order.payment_method), amount: order.grand_total }]
}

// One row per refund, each naming its Payment Entry; the total alone when the entries are unknown.
function refundRows(order) {
  if (!order.refunds?.length) {
    return [{ key: 'refunded', label: __('Refunded'), amount: -order.refunded_amount, at: order.refunded_on }]
  }
  return order.refunds.map((refund) => ({
    key: `refund-${refund.name}`,
    label: __('Refunded'),
    amount: -refund.amount,
    at: refund.date,
    entry: refund.name,
  }))
}

function paidRows(order, paid) {
  const rows = [{ key: 'paid', label: withMethod(__('Paid'), order.payment_method), amount: paid }]
  if (order.refunded_amount > 0) {
    rows.push(...refundRows(order), {
      key: 'net',
      label: __('Net payment'),
      amount: paid - order.refunded_amount,
      strong: true,
    })
  }
  return rows
}

/**
 * The rows the payment card's heading and total do not already say: a lone row for the whole total goes,
 * except "To collect on delivery", which says the cash is still to come.
 */
export function ledgerRows(order) {
  const rows = paymentRows(order)
  const isRepeat = rows.length === 1 && rows[0].amount === order.grand_total && order.payment_state.key !== 'cod'
  return isRepeat ? [] : rows
}

/** The method beside the payment state, left out when the state already names it ("Cash on delivery"). */
export function shownPaymentMethod(order) {
  const method = order.payment_method
  return method && method !== order.payment_state?.label ? method : null
}

const SETTLED = ['cancelled', 'returned', 'delivered', 'shipped', 'fulfilled']

/** The one thing the owner has to do next on this order, or null when it needs nothing from them. */
export function nextStep(order) {
  const stage = order.state.key
  if (SETTLED.includes(stage)) return null
  if (stage === 'confirmation_pending') {
    return __('Check this order with the customer, then confirm it. It cannot ship before then.')
  }
  if (order.payment_state.key === 'pending') return __('This order is not paid yet. Ship it once the payment arrives.')
  if (!order.can_fulfil) return null
  const units = unitsToShip(order.items)
  if (stage === 'partly_fulfilled') {
    return units === 1
      ? __('1 unit still has to ship. Pack it, then mark it as shipped.')
      : __('{0} units still have to ship. Pack them, then mark them as shipped.', [units])
  }
  return __('Ready to ship. Pack the items, then mark the order as shipped.')
}
