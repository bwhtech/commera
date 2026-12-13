import { dayjs } from 'frappe-ui'
import { language } from './boot'
import { formatDate, formatter, money } from './formatter'
import { __ } from './translation'

export { compactMoney, count, exactMoney, formatDate, money, moneyIn, monthName, symbolFor } from './formatter'

export const discountMoney = (n, format = money) => `−${format(n)}`

// Friendly quote identifier (Q-00018) while keeping the underlying Quotation name for routing.
export function quoteDisplayId(name) {
  const raw = String(name ?? '').trim()
  return raw.startsWith('CART-') ? `Q-${raw.slice(5)}` : raw
}

// Grouped numeric display for currency inputs when blurred (respects store number_format).
export function formatGroupedNumber(value) {
  const num = Number(value)
  if (!Number.isFinite(num) || num === 0) return ''
  return formatter.number(num, Number.isInteger(num) ? 0 : 2)
}

// Dates name their month, so 08-12 is never read as August or December: "14 Nov 2026" in the
// shop's language, and "14 Nov" in a list row when it is this year.
const dayAndMonth = new Intl.DateTimeFormat([language, 'en'], {
  day: 'numeric',
  month: 'short',
  timeZone: 'UTC',
  calendar: 'gregory',
  numberingSystem: 'latn',
})

export const longDate = (iso) => (iso ? formatDate(iso, 'medium') : '—')

export function shortDate(iso) {
  if (!iso) return '—'
  if (dayjs(iso).year() !== dayjs().year()) return longDate(iso)
  return dayAndMonth.format(new Date(`${String(iso).slice(0, 10)}T00:00:00Z`))
}

const graphemes = new Intl.Segmenter(undefined, { granularity: 'grapheme' })

export const initialOf = (name) => graphemes.segment(name ?? '')[Symbol.iterator]().next().value?.segment ?? ''

const LABELS = {
  missing: __('Missing'),
  outdated: __('Outdated'),
  unsaved: __('Unsaved'),
  paid: __('Paid'),
  payment_due: __('Payment due'),
  pending: __('Payment pending'),
  refunded: __('Refunded'),
  partially_refunded: __('Partly refunded'),
  partially_paid: __('Partly paid'),
  unfulfilled: __('Unfulfilled'),
  fulfilled: __('Shipped'),
  partial: __('Partly fulfilled'),
  delivered: __('Delivered'),
  cancelled: __('Cancelled'),
  active: __('Active'),
  draft: __('Draft'),
  archived: __('Archived'),
  published: __('Published'),
  unpublished: __('Unpublished'),
  sent: __('Sent'),
  queued: __('Queued'),
  sending: __('Sending'),
  retrying: __('Retrying'),
  failed: __('Failed'),
  scheduled: __('Scheduled'),
  expired: __('Expired'),
  used_up: __('Used up'),
  disabled: __('Disabled'),
  requested: __('Requested'),
  quoted: __('Quoted'),
  accepted: __('Accepted'),
  declined: __('Declined'),
  approved: __('Approved'),
  rejected: __('Rejected'),
  b2b_pending: __('Pending approval'),
}

export const label = (key) => LABELS[key] ?? key

// One lookup for every status pill in the app. Orders: amber only where the owner has to act, green
// delivered, blue on its way, gray for the normal case (paid), work in progress or settled, red cancelled.
const THEMES = {
  missing: 'red',
  outdated: 'amber',
  unsaved: 'blue',
  paid: 'gray',
  delivered: 'green',
  active: 'green',
  published: 'green',
  sent: 'green',
  pending: 'amber',
  payment_due: 'amber',
  partial: 'amber',
  to_fulfil: 'amber',
  partly_fulfilled: 'amber',
  confirmation_pending: 'amber',
  shipped: 'blue',
  fulfilled: 'blue',
  scheduled: 'blue',
  used_up: 'amber',
  unfulfilled: 'red',
  cancelled: 'red',
  failed: 'red',
  refunded: 'gray',
  partially_refunded: 'gray',
  partially_paid: 'amber',
  cod: 'gray',
  not_charged: 'gray',
  awaiting_payment: 'gray',
  delivery_note_drafted: 'gray',
  packed: 'gray',
  draft: 'gray',
  unpublished: 'gray',
  archived: 'gray',
  expired: 'gray',
  disabled: 'gray',
  returned: 'gray',
  requested: 'amber',
  quoted: 'blue',
  accepted: 'green',
  declined: 'red',
  approved: 'green',
  rejected: 'red',
  b2b_pending: 'amber',
}

export const statusTheme = (key) => THEMES[key] ?? 'gray'

// Keep variant price ranges consistent across screens.
export function priceRange(low, high) {
  if (low == null && high == null) return __('No price')
  if (low === high) return money(low)
  return `${money(low)} – ${money(high)}`
}

// Red-7 and amber-8 pass AA for small stock counts on both white and dark surfaces.
export function stockTone(qty) {
  if (qty <= 0) return 'text-ink-red-7'
  if (qty <= 5) return 'text-ink-amber-8'
  return 'text-ink-gray-7'
}
