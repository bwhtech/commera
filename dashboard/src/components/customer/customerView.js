import { __ } from '../../data/translation.js'

const LAPSED_AFTER_DAYS = 90

// A trend needs a few points: two or three bars are better read as the numbers beside them.
export const CHART_MIN_MONTHS = 4

/** Where the customer stands, for the header badge: no orders, lapsed, repeat or new. */
export function lifecycleOf(orders, daysSinceLastOrder) {
  if (!orders) return { label: __('No orders yet'), theme: 'gray' }
  if (daysSinceLastOrder > LAPSED_AFTER_DAYS) return { label: __('Lapsed'), theme: 'red' }
  if (orders > 1) return { label: __('Repeat'), theme: 'green' }
  return { label: __('New'), theme: 'blue' }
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
