import { __ } from '../../data/translation.js'

export const SORT_CHOICES = [
  { key: 'date', direction: 'desc', label: __('Newest') },
  { key: 'date', direction: 'asc', label: __('Oldest') },
  { key: 'total', direction: 'desc', label: __('Total, high to low') },
  { key: 'total', direction: 'asc', label: __('Total, low to high') },
  { key: 'customer', direction: 'asc', label: __('Customer, A to Z') },
]

// Paid, COD, and not charged are the normal case: render as plain text instead of badges.
const PLAIN_PAYMENT_INK = { paid: 'text-ink-gray-6', cod: 'text-ink-gray-6', not_charged: 'text-ink-gray-5' }

export const isPlainPayment = (state) => Boolean(PLAIN_PAYMENT_INK[state?.key])
export const plainPaymentInk = (state) => PLAIN_PAYMENT_INK[state?.key]
