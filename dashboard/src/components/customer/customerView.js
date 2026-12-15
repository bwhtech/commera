import { __ } from '../../data/translation.js'

const LAPSED_AFTER_DAYS = 90

// A trend needs a few points: two or three bars are better read as the numbers beside them.
export const CHART_MIN_MONTHS = 4

// Repeat means two paid orders, the rule behind the list's Repeat tab (customers.REPEAT_PAID_ORDERS).
const REPEAT_PAID_ORDERS = 2

/**
 * Where the customer stands, for the header's gray badge and its tooltip's rule: no orders, lapsed, repeat or new. Orders that
 * were all refunded or never paid earn no badge: neither New nor Repeat would be true.
 */
export function lifecycleOf({ orders, paid_orders: paidOrders }, daysSinceLastOrder) {
  if (!orders) return { label: __('No orders yet') }
  if (daysSinceLastOrder > LAPSED_AFTER_DAYS) {
    return { label: __('Lapsed'), hint: __('No order in the last {0} days.', [LAPSED_AFTER_DAYS]) }
  }
  if (paidOrders >= REPEAT_PAID_ORDERS) {
    return { label: __('Repeat'), hint: __('{0} paid orders. Repeat means {1} or more.', [paidOrders, REPEAT_PAID_ORDERS]) }
  }
  if (!paidOrders) return null
  return { label: __('New'), hint: __('1 paid order. Repeat starts at {0}.', [REPEAT_PAID_ORDERS]) }
}

/** Every order the list can sort by, for the sort button. The first is the default. */
export const SORT_CHOICES = [
  { key: 'since', direction: 'desc', label: __('Newest customers') },
  { key: 'name', direction: 'asc', label: __('Customer name') },
  { key: 'orders', direction: 'desc', label: __('Most orders') },
  { key: 'spent', direction: 'desc', label: __('Highest spent') },
  { key: 'last_order', direction: 'desc', label: __('Ordered most recently') },
]

/**
 * The parts the order count is made of, in the Orders list's words, so they add up to it:
 * ["4 paid", "1 cash on delivery"], one line each. Cancelled orders are not in it.
 */
export function orderCountNote(record) {
  const { orders, paid_orders: paid, refunded_orders: refunded } = record
  if (orders && paid === orders) return [__('All paid')]
  const cashOnDelivery = record.cash_on_delivery_orders
  const pending = record.payment_pending_orders
  const parts = [
    paid && __('{0} paid', [paid]),
    cashOnDelivery && __('{0} cash on delivery', [cashOnDelivery]),
    pending && __('{0} payment pending', [pending]),
    refunded && __('{0} refunded', [refunded]),
  ]
  const shown = parts.filter(Boolean)
  return shown.length ? shown : null
}

/**
 * The order count, with why nothing is spent when nothing is: "2 orders · refunded" when the money was
 * given back, "2 orders · none paid" when none came in. Used by the Customers list and Order detail.
 */
export function orderCountLine({ orders, spent, refunded_orders: refunded }) {
  if (!orders) return __('No orders yet')
  const counted = orders === 1 ? __('1 order') : __('{0} orders', [orders])
  if (spent > 0) return counted
  return refunded ? __('{0} · refunded', [counted]) : __('{0} · none paid', [counted])
}

/** The line under a customer's name that tells two of one name apart: their email, else their city when no City column shows it. */
export function contactLineOf({ email, city }, { cityShown = false } = {}) {
  return email || (cityShown ? '' : city) || ''
}

/** The name to address the customer by in a button: their first word. */
export function firstNameOf(name) {
  return String(name ?? '').trim().split(/\s+/)[0] || ''
}

/** The months to chart, from the first with money in it, or none when too few months have any. */
export function chartMonths(months) {
  const withSpend = months.filter((month) => month.spent).length
  if (withSpend < CHART_MIN_MONTHS) return []
  return months.slice(months.findIndex((month) => month.spent))
}

/** The rail's secondary facts, each only when the customer has it. */
export function factsOf(record, formatDate) {
  const facts = []
  if (record.first_order) facts.push({ label: __('First order'), value: formatDate(record.first_order) })
  if (record.days_between_orders) {
    facts.push({ label: __('Orders about every'), value: __('{0} days', [record.days_between_orders]) })
  }
  if (record.payment_mode) facts.push({ label: __('Usually pays by'), value: record.payment_mode })
  if (record.acquisition?.source) {
    const { source, campaign } = record.acquisition
    facts.push({ label: __('Came from'), value: [source, campaign].filter(Boolean).join(' · '), capitalize: true })
  }
  return facts
}
