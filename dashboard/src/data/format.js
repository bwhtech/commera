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
}

export const statusTheme = (key) => THEMES[key] ?? 'gray'

// A product's sellable units rarely share one price — this is the one place
// that decides how a low/high pair reads, so every screen with a price range
// agrees on it.
export function priceRange(low, high) {
  if (low == null && high == null) return __('No price')
  if (low === high) return money(low)
  return `${money(low)} – ${money(high)}`
}

// The -7/-8 steps, not the -6/-7 ones: a stock count is 13-14px text, and only these pass AA on
// both a white and a dark surface (red-7 6.70:1 / 6.88:1, amber-8 7.14:1 / 10.87:1; amber-7 is
// 3.90:1 on white).
export function stockTone(qty) {
  if (qty <= 0) return 'text-ink-red-7'
  if (qty <= 5) return 'text-ink-amber-8'
  return 'text-ink-gray-7'
}
