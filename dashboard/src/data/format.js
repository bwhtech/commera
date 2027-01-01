import { Formatter } from '../../../packages/storefront/formatter.js'
import { bootValue, direction, language } from './boot.js'
import { __ } from './translation.js'

// Storefront formatter fed by the boot payload; nothing here reads the browser's locale.
const storeCurrency = bootValue('currency', 'INR')

export const formatter = new Formatter({
  language,
  direction,
  number_format: bootValue('number_format', '#,###.##'),
  store_currency: storeCurrency,
  currency_symbols: bootValue('currency_symbols', {}),
  money_formats: bootValue('money_formats', {}),
  date_formats: bootValue('date_formats', {}),
})

// Dashboard figures are whole units: cents add noise to lists and stat cards.
export const money = (amount) => formatter.money(amount, storeCurrency, 0)

const exactDigits = (amount) => (Number.isInteger(Number(amount ?? 0)) ? 0 : 2)

// A rate band edge such as 499.99 must not round up into the next band's 500.
export const exactMoney = (amount) => formatter.money(amount, storeCurrency, exactDigits(amount))

// For an amount kept in a currency of its own; blank means the site's currency.
export function moneyIn(amount, currency = storeCurrency, precision) {
  const code = currency || storeCurrency
  if (Number.isInteger(Number(amount ?? 0))) return formatter.money_text(amount, code, 0)
  if (!/^[A-Z]{3}$/.test(code)) return formatter.money_text(amount, code, exactDigits(amount))
  const configured = formatter.money_formats[code]?.precision
  const digits = precision ?? configured ?? new Intl.NumberFormat('en', { style: 'currency', currency: code })
    .resolvedOptions().maximumFractionDigits
  return formatter.money_text(amount, code, digits)
}

export const compactMoney = (amount) => formatter.compact_money(amount, storeCurrency)

export const count = (value) => formatter.number(value ?? 0)

export const symbolFor = (currency = storeCurrency) => formatter.symbol(currency).trim()

export const formatDate = (value, style = 'medium') => formatter.date(value, style)

export function monthName(month) {
  return new Intl.DateTimeFormat([language, 'en'], {
    month: 'long',
    timeZone: 'UTC',
    calendar: 'gregory',
    numberingSystem: 'latn',
  }).format(new Date(Date.UTC(2000, month - 1, 1)))
}

const monthAndYear = new Intl.DateTimeFormat([language, 'en'], {
  month: 'long',
  year: 'numeric',
  timeZone: 'UTC',
  calendar: 'gregory',
  numberingSystem: 'latn',
})

export const monthYear = (iso) => monthAndYear.format(new Date(`${iso}T00:00:00Z`))

export const discountMoney = (n, format = money) => `−${format(n)}`

// Dates name their month in the shop's language, omitting the year when it matches this year.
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
  const date = new Date(`${String(iso).slice(0, 10)}T00:00:00Z`)
  if (date.getUTCFullYear() !== new Date().getUTCFullYear()) return longDate(iso)
  return dayAndMonth.format(date)
}

const dayRange = new Intl.DateTimeFormat([language, 'en'], {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  timeZone: 'UTC',
  calendar: 'gregory',
  numberingSystem: 'latn',
})

/** Two dates as one phrase that says the shared parts once, such as "Jan 1 – 11, 2027". */
export const dateRange = (startIso, endIso) => dayRange.formatRange(new Date(`${startIso}T00:00:00Z`), new Date(`${endIso}T00:00:00Z`))

const clockTime = new Intl.DateTimeFormat([language, 'en'], {
  hour: 'numeric',
  minute: '2-digit',
  timeZone: 'UTC',
  numberingSystem: 'latn',
})

export function shortDateTime(iso) {
  if (!iso) return '—'
  const datePart = shortDate(iso)
  const match = String(iso).match(/[T ](\d{2}):(\d{2})/)
  if (!match) return datePart
  const timePart = clockTime.format(new Date(Date.UTC(2000, 0, 1, Number(match[1]), Number(match[2]))))
  return `${datePart}, ${timePart}`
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
  frozen: __('Frozen'),
  exhausted: __('Exhausted'),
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

// One lookup for every status pill in the app: amber needs action, green delivered, blue in transit, red cancelled.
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
  gift_card_unissued: 'amber',
  gift_card_scheduled: 'blue',
  gift_card_sending: 'green',
  gift_card_sent: 'green',
  gift_card_failed: 'red',
  partly_fulfilled: 'amber',
  confirmation_pending: 'amber',
  shipped: 'blue',
  fulfilled: 'blue',
  scheduled: 'blue',
  frozen: 'amber',
  exhausted: 'gray',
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

export const wholesaleStatus = (status) => (status ? `wholesale_${String(status).toLowerCase()}` : null)

export const quoteStatusKey = (status) => `quote_${String(status || 'requested').toLowerCase()}`

export function quoteDisplayId(name) {
  const raw = String(name || '').trim()
  if (raw.startsWith('SAL-QTN-')) return `Q-${raw.slice(8)}`
  if (raw.startsWith('CART-')) return `Q-${raw.slice(5)}`
  return raw
}

export const statusTheme = (key) => THEMES[key] ?? 'gray'

export function priceRange(low, high) {
  if (low == null && high == null) return __('No price')
  if (low === high) return money(low)
  return `${money(low)} – ${money(high)}`
}

// Store default (inventory.LOW_STOCK_THRESHOLD) when a product sets no custom low-stock level.
export const DEFAULT_LOW_STOCK_LEVEL = 5

// Red-7 and amber-8 pass AA for small stock counts on both light and dark surfaces.
export const STOCK_TONES = { out: 'text-ink-red-7', low: 'text-ink-amber-8' }

export function stockStatus(qty, restockLevel = DEFAULT_LOW_STOCK_LEVEL) {
  const available = qty ?? 0
  if (available <= 0) return 'out'
  if (available <= (restockLevel ?? DEFAULT_LOW_STOCK_LEVEL)) return 'low'
  return 'in_stock'
}

export const stockTone = (qty, restockLevel = DEFAULT_LOW_STOCK_LEVEL) =>
  STOCK_TONES[stockStatus(qty, restockLevel)] ?? ''
