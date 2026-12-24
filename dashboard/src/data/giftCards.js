import { bootValue } from './boot.js'
import { __ } from './translation.js'

export const DEFAULT_DENOMINATIONS = [25, 50, 100, 250]

export const GIFT_CARD_TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Active'), value: 'active', counted: true },
  { label: __('Scheduled'), value: 'scheduled', counted: true },
  { label: __('Frozen'), value: 'frozen', counted: true },
  { label: __('Exhausted'), value: 'exhausted' },
  { label: __('Expired'), value: 'expired' },
  { label: __('Disabled'), value: 'disabled' },
]

export const GIFT_CARD_SORT_CHOICES = [
  { key: 'created', direction: 'desc', label: __('Newest') },
  { key: 'balance', direction: 'desc', label: __('Balance, high to low') },
  { key: 'initial_value', direction: 'desc', label: __('Initial value, high to low') },
  { key: 'expires_on', direction: 'asc', label: __('Expiring soonest') },
  { key: 'status', direction: 'asc', label: __('Status') },
]

export const GIFT_CARD_SOURCES = [
  { label: __('All sources'), value: '' },
  { label: __('Purchased'), value: 'Purchased' },
  { label: __('Manual'), value: 'Manual' },
  { label: __('Refund'), value: 'Refund' },
  { label: __('Bulk Import'), value: 'Bulk Import' },
  { label: __('Automation'), value: 'Automation' },
]

export const SOURCE_LABELS = {
  Purchased: __('Purchased'),
  Manual: __('Manual'),
  Refund: __('Refund'),
  'Bulk Import': __('Bulk Import'),
  Automation: __('Automation'),
}

export const TRANSACTION_TYPE_LABELS = {
  Issue: __('Issued'),
  Redeem: __('Redeemed'),
  Refund: __('Refunded'),
  Credit: __('Balance added'),
  Debit: __('Balance deducted'),
  Expire: __('Expired'),
  Disable: __('Disabled'),
  Breakage: __('Breakage'),
}

export const EXPIRY_POLICY_OPTIONS = [
  { label: __('Never expires'), value: 'Never' },
  { label: __('Expire after duration'), value: 'After Duration' },
]

export const EXPIRY_UNIT_OPTIONS = [
  { label: __('Days'), value: 'Days' },
  { label: __('Months'), value: 'Months' },
  { label: __('Years'), value: 'Years' },
]

const BALANCE_METER_WIDTHS = [
  'w-0',
  'w-[5%]',
  'w-[10%]',
  'w-[15%]',
  'w-[20%]',
  'w-[25%]',
  'w-[30%]',
  'w-[35%]',
  'w-[40%]',
  'w-[45%]',
  'w-[50%]',
  'w-[55%]',
  'w-[60%]',
  'w-[65%]',
  'w-[70%]',
  'w-[75%]',
  'w-[80%]',
  'w-[85%]',
  'w-[90%]',
  'w-[95%]',
  'w-full',
]

const MASK_NOISE_RE = /[•*\u2022\u00B7\s-]+/g

export function giftCardStatusKey(status) {
  return String(status || '').trim().toLowerCase()
}

export function sourceLabel(source) {
  return SOURCE_LABELS[source] ?? source ?? '—'
}

export function transactionTypeLabel(type) {
  return TRANSACTION_TYPE_LABELS[type] ?? type ?? '—'
}

export function giftCardOwnerHeading(item) {
  if (item?.recipient_name || item?.recipient_email) {
    return item.recipient_name || item.recipient_email
  }
  return item?.customer_name || item?.customer || item?.purchaser_email || '—'
}

export function giftCardMobileSubline(item, formatDate) {
  const owner = giftCardOwnerHeading(item)
  const lead = owner && owner !== '—' ? owner : sourceLabel(item?.source)
  const date = formatDate(item?.creation)
  if (lead && lead !== '—' && date) return `${lead} · ${date}`
  return lead && lead !== '—' ? lead : date || item?.name || ''
}

export function compactMaskedCode(cardOrCode) {
  if (!cardOrCode) return ''
  if (typeof cardOrCode === 'object') {
    const last = String(cardOrCode.last_characters ?? '').replace(MASK_NOISE_RE, '').slice(-4)
    if (last) return `•••• ${last}`
    return compactMaskedCode(cardOrCode.masked_code)
  }
  const raw = String(cardOrCode).trim()
  if (!raw) return ''
  const suffix = raw.replace(MASK_NOISE_RE, '').slice(-4)
  return suffix ? `•••• ${suffix}` : '••••'
}

export function balancePercent(balance, initialValue) {
  const initial = Number(initialValue) || 0
  if (initial <= 0) return 0
  const current = Math.max(0, Number(balance) || 0)
  return Math.min(100, Math.round((current / initial) * 100))
}

export function balanceBarWidthClass(balance, initialValue) {
  const pct = balancePercent(balance, initialValue)
  if (pct <= 0) return Number(balance) > 0 && Number(initialValue) > 0 ? 'w-[5%]' : 'w-0'
  const index = Math.min(BALANCE_METER_WIDTHS.length - 1, Math.round(pct / 5))
  return BALANCE_METER_WIDTHS[Math.max(1, index)]
}

export function formatOptionalLimit(value) {
  if (value === null || value === undefined || value === '' || value === 0) return ''
  return String(value)
}

export function parseOptionalLimit(value) {
  const raw = String(value ?? '').trim()
  if (!raw) return 0
  const parsed = Number(raw)
  return Number.isFinite(parsed) && parsed > 0 ? parsed : 0
}

// Consumes server-computed capabilities when present; falls back cleanly on partial objects.
export function cardCapabilities(card) {
  if (!card) {
    return {
      canEditCard: false,
      canEditRecipient: false,
      canResendRecipient: false,
      canResendCustomer: false,
      canCredit: false,
      canDebit: false,
      canFreeze: false,
      canUnfreeze: false,
      canDisable: false,
      canRecognizeBreakage: false,
    }
  }
  const caps = card.capabilities
  if (caps && typeof caps === 'object') {
    return {
      canEditCard: Boolean(caps.can_edit_card),
      canEditRecipient: Boolean(caps.can_edit_recipient),
      canResendRecipient: Boolean(caps.can_resend_recipient),
      canResendCustomer: Boolean(caps.can_resend_customer),
      canCredit: Boolean(caps.can_credit),
      canDebit: Boolean(caps.can_debit),
      canFreeze: Boolean(caps.can_freeze),
      canUnfreeze: Boolean(caps.can_unfreeze),
      canDisable: Boolean(caps.can_disable),
      canRecognizeBreakage: Boolean(caps.can_recognize_breakage),
    }
  }
  const status = card.status
  const balance = Number(card.balance || 0)
  const reserved = Number(card.reserved_amount || 0)
  const available = Number(card.available_balance ?? Math.max(balance - reserved, 0))
  const canEditRecipient =
    status !== 'Disabled' &&
    (typeof card.can_edit_recipient === 'boolean'
      ? card.can_edit_recipient
      : !card.notification_sent_at || card.delivery_status === 'failed')
  return {
    canEditCard: status !== 'Disabled',
    canEditRecipient,
    canResendRecipient: Boolean(status !== 'Disabled' && status !== 'Scheduled' && card.recipient_email),
    canResendCustomer: Boolean(status !== 'Disabled' && (card.purchaser_email || card.customer)),
    canCredit: status !== 'Disabled' && status !== 'Expired',
    canDebit: status === 'Active' && available > 0,
    canFreeze: status === 'Active',
    canUnfreeze: status === 'Frozen',
    canDisable: status !== 'Disabled' && reserved === 0,
    canRecognizeBreakage: Boolean(
      ['Expired', 'Disabled'].includes(status) &&
        balance > 0 &&
        reserved === 0 &&
        !String(card.breakage_journal_entry ?? '').trim(),
    ),
  }
}

export function describeCardDelivery(card, { shortDateTime, longDate, canEditRecipient = false } = {}) {
  const status = resolveDeliveryStatus(card)
  const isError = status === 'failed' || status === 'resend_failed'
  const fmtDateTime = (value) => (shortDateTime ? shortDateTime(value) : String(value ?? ''))
  const fmtDate = (value) => (longDate ? longDate(value) : String(value ?? ''))

  if (status === 'queued') {
    return {
      status,
      isError: false,
      badge: { label: __('Sending shortly'), theme: 'amber' },
      recipientText: __('Sending shortly'),
      customerText: __('Sending to customer shortly.'),
    }
  }
  if (status === 'resend_failed') {
    return {
      status,
      isError: true,
      badge: { label: __('Resend failed'), theme: 'red' },
      recipientText: card?.notification_delivered_at
        ? __('Sent {0}. Latest resend failed. Use Resend to try again.', [
            fmtDateTime(card.notification_delivered_at),
          ])
        : __('Previously sent. Latest resend failed. Use Resend to try again.'),
      customerText: card?.notification_delivered_at
        ? __('Sent to customer on {0}. Latest resend failed. Use Resend to try again.', [
            fmtDateTime(card.notification_delivered_at),
          ])
        : __('Previously sent to customer. Latest resend failed. Use Resend to try again.'),
    }
  }
  if (status === 'failed') {
    return {
      status,
      isError: true,
      badge: { label: __('Delivery failed'), theme: 'red' },
      recipientText: canEditRecipient
        ? __('Delivery failed. Edit the recipient email if needed, then resend.')
        : __('Delivery failed. Use Resend to try again.'),
      customerText: __('Customer email failed. Use Resend to try again.'),
    }
  }
  if (status === 'sent') {
    return {
      status,
      isError: false,
      badge: { label: __('Sent'), theme: 'green' },
      recipientText: card?.notification_sent_at
        ? __('Sent {0}', [fmtDateTime(card.notification_sent_at)])
        : __('Sent'),
      customerText: card?.notification_sent_at
        ? __('Delivered to customer on {0}.', [fmtDateTime(card.notification_sent_at)])
        : __('No separate recipient configured.'),
    }
  }
  if (status === 'scheduled') {
    return {
      status,
      isError: false,
      badge: { label: __('Scheduled'), theme: 'blue' },
      recipientText: card?.send_on ? __('Scheduled for {0}', [fmtDate(card.send_on)]) : __('Not sent yet'),
      customerText: __('No separate recipient configured.'),
    }
  }
  return {
    status,
    isError,
    badge: { label: __('Not sent'), theme: 'gray' },
    recipientText: card?.send_on ? __('Scheduled for {0}', [fmtDate(card.send_on)]) : __('Not sent yet'),
    customerText: __('No separate recipient configured.'),
  }
}

export function buildRecipientUpdatePayload(cardName, draft, timezoneOffset = null) {
  const email = String(draft.email ?? '').trim()
  const sendOn = String(draft.sendOn ?? '').trim()
  const payload = {
    name: cardName,
    send_to_recipient: email ? 1 : 0,
    recipient_name: String(draft.name ?? '').trim(),
    recipient_email: email,
    recipient_message: String(draft.message ?? '').trim(),
    send_on: sendOn,
  }
  if (sendOn && timezoneOffset != null) {
    payload.recipient_timezone_offset = Number(timezoneOffset)
  }
  return payload
}

export function parseDenominationsDraft(rows) {
  const nonBlank = (rows ?? []).map((value) => String(value ?? '').trim()).filter((value) => value !== '')
  if (!nonBlank.length) {
    return { amounts: [], error: __('Add at least one denomination.') }
  }
  const seen = new Set()
  const amounts = []
  for (const raw of nonBlank) {
    const parsed = Math.round(Number(raw) * 100) / 100
    if (!Number.isFinite(parsed) || parsed <= 0) {
      return { amounts: [], error: __('Each denomination must be greater than zero.') }
    }
    if (!seen.has(parsed)) {
      seen.add(parsed)
      amounts.push(parsed)
    }
  }
  amounts.sort((first, second) => first - second)
  return { amounts, error: '' }
}

export function getCurrencyOptions(extraCurrencies = []) {
  const storeCurrency = bootValue('currency', 'INR')
  const symbols = bootValue('currency_symbols', {})
  const codes = new Set([storeCurrency, ...Object.keys(symbols), ...extraCurrencies].filter(Boolean))
  return [...codes].sort().map((code) => ({ label: code, value: code }))
}

export function activeCustomerBalanceByCurrency(cards) {
  const totals = new Map()
  for (const card of cards ?? []) {
    if (!['Active', 'Scheduled'].includes(card.status)) continue
    const balance = Number(card.balance) || 0
    if (balance <= 0) continue
    const currency = card.currency || bootValue('currency', 'INR')
    totals.set(currency, Math.round(((totals.get(currency) ?? 0) + balance) * 100) / 100)
  }
  return [...totals.entries()].map(([currency, amount]) => ({ currency, amount }))
}

function resolveDeliveryStatus(card) {
  if (!card) return 'created'
  if (card.delivery_status) return card.delivery_status
  if (card.status === 'Scheduled') return 'scheduled'
  if (card.notification_sent_at) return 'sent'
  if (card.send_on) return 'scheduled'
  return 'created'
}
