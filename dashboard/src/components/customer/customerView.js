import { __ } from '../../data/translation.js'

const LAPSED_AFTER_DAYS = 90

// A trend needs a few points: two or three bars are better read as the numbers beside them.
export const CHART_MIN_MONTHS = 4

// Repeat means two paid orders, the rule behind the list's Repeat tab (customers.REPEAT_PAID_ORDERS).
const REPEAT_PAID_ORDERS = 2

/**
 * Where the customer stands, for the header badge: no orders, lapsed, repeat or new. Orders that were
 * all refunded or never paid earn no badge: neither New nor Repeat would be true.
 */
export function lifecycleOf({ orders, paid_orders: paidOrders }, daysSinceLastOrder) {
  if (!orders) return { label: __('No orders yet'), theme: 'gray' }
  if (daysSinceLastOrder > LAPSED_AFTER_DAYS) return { label: __('Lapsed'), theme: 'red' }
  if (paidOrders >= REPEAT_PAID_ORDERS) return { label: __('Repeat'), theme: 'green' }
  return paidOrders ? { label: __('New'), theme: 'blue' } : null
}

/** Every order the list can sort by, for widths where the sortable columns are hidden. The first is the default. */
export const SORT_CHOICES = [
  { key: 'since', direction: 'desc', label: __('Newest customers') },
  { key: 'name', direction: 'asc', label: __('Customer name') },
  { key: 'orders', direction: 'desc', label: __('Most orders') },
  { key: 'spent', direction: 'desc', label: __('Highest spent') },
]

/** The sort menu's options, with the current order checked. */
export function sortMenu(current, pick) {
  return SORT_CHOICES.map(({ key, direction, label }) => {
    const selected = current.key === key && current.direction === direction
    return { label, selected, icon: selected ? 'lucide-check' : null, onClick: () => pick({ key, direction }) }
  })
}

/** "5" with what is outside the figures: "4 paid · 1 cancelled". */
export function orderCountNote({ orders, paid_orders: paidOrders, cancelled_orders: cancelled }) {
  const parts = []
  if (orders) parts.push(__('{0} paid', [paidOrders]))
  if (cancelled) parts.push(__('{0} cancelled', [cancelled]))
  return parts.join(' · ')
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
