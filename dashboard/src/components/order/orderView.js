import { __ } from '../../data/translation.js'

/** The tabs with the size of each work queue in its label, once the list has counted them. */
export function labelTabs(tabs, counts) {
  return tabs.map(({ label, value, counted }) => {
    const count = counts?.[value]
    return { value, label: counted && count ? `${label} (${count})` : label }
  })
}

/** Clicking a column sorts by it; clicking it again turns the direction round. Names start a-z. */
export function nextSort(current, key) {
  if (current.key === key) return { key, direction: current.direction === 'asc' ? 'desc' : 'asc' }
  return { key, direction: key === 'customer' ? 'asc' : 'desc' }
}

const unitsLeft = (item) => Math.max(item.qty - item.delivered_qty, 0)

/** Units still to ship from the store; a supplier ships its own lines. */
export function unitsToShip(items) {
  return items.filter((item) => !item.delivered_by_supplier).reduce((sum, item) => sum + unitsLeft(item), 0)
}

/**
 * The lines of a part-shipped order in two groups, so whoever packs the rest sees what goes in the box.
 * A line that went out in part stays with what is to ship. `split` is false unless both groups have lines.
 */
export function groupItems(items) {
  const toShip = items.filter((item) => item.delivered_qty < item.qty)
  const shipped = items.filter((item) => item.delivered_qty >= item.qty)
  const hasShippedUnits = items.some((item) => item.delivered_qty > 0)
  return {
    split: hasShippedUnits && toShip.length > 0,
    toShip,
    shipped,
    toShipUnits: toShip.reduce((sum, item) => sum + unitsLeft(item), 0),
    shippedUnits: items.reduce((sum, item) => sum + Math.min(item.delivered_qty, item.qty), 0),
  }
}

const withMethod = (label, method) => (method ? `${label} · ${method}` : label)

/**
 * The money rows under an order's total: what was paid and how, any refund and what is left, or what
 * is still owed. A cancelled order that took no money owes nothing, so it has no rows.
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

function paidRows(order, paid) {
  const rows = [{ key: 'paid', label: withMethod(__('Paid'), order.payment_method), amount: paid }]
  if (order.refunded_amount > 0) {
    rows.push(
      { key: 'refunded', label: __('Refunded'), amount: -order.refunded_amount },
      { key: 'net', label: __('Net payment'), amount: paid - order.refunded_amount, strong: true },
    )
  }
  return rows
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
    return units === 1 ? __('1 item still has to ship.') : __('{0} items still have to ship.', [units])
  }
  return __('Ready to ship. Pack the items, then mark the order as shipped.')
}
