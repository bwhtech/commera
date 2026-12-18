import { dayjs } from 'frappe-ui'
import { language } from './boot'
import { formatDate, money } from './formatter'
import { __ } from './translation'

export { compactMoney, count, exactMoney, formatDate, money, moneyIn, monthName, symbolFor } from './formatter'

export const discountMoney = (n, format = money) => `−${format(n)}`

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
  wholesale_approved: __('Wholesale'),
  wholesale_pending: __('Wholesale request'),
  wholesale_rejected: __('Wholesale declined'),
  quote_requested: __('Requested'),
  quote_quoted: __('Quoted'),
  quote_accepted: __('Accepted'),
  quote_declined: __('Declined'),
  quote_superseded: __('Replaced'),
  quote_expired: __('Expired'),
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
  wholesale_approved: 'blue',
  wholesale_pending: 'amber',
  wholesale_rejected: 'gray',
  quote_requested: 'amber',
  quote_quoted: 'blue',
  quote_accepted: 'green',
  quote_declined: 'gray',
  quote_superseded: 'gray',
  quote_expired: 'gray',
}

// A Customer's wholesale status (Pending, Approved, Rejected) as a StatusBadge key; null when never applied.
export const wholesaleStatus = (status) => (status ? `wholesale_${String(status).toLowerCase()}` : null)

export const quoteStatusKey = (status) => `quote_${String(status || 'requested').toLowerCase()}`

export function quoteDisplayId(name) {
  const raw = String(name || '').trim()
  if (raw.startsWith('SAL-QTN-')) return `Q-${raw.slice(8)}`
  if (raw.startsWith('CART-')) return `Q-${raw.slice(5)}`
  return raw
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
