import { computed, ref } from 'vue'
import { bootValue } from './boot.js'
import { __ } from './translation.js'

export const DEFAULT_DENOMINATIONS = [25, 50, 100, 250]
export const MAX_BULK_COUNT = 1000
export const MAX_CODE_PREFIX_LENGTH = 8

export const BULK_CSV_SAMPLE = [
  'code,balance,currency,initial_value,customer,recipient_email,recipient_name,expires_on,note',
  'SHOP-2026-1001,75.00,INR,100.00,,alex@example.com,Alex,2027-12-31,Migrated from Shopify',
].join('\r\n')

const CSV_CODE_HEADERS = new Set(['code', 'gift_card_code', 'card_code'])
const CSV_BALANCE_HEADERS = new Set(['balance', 'remaining_balance', 'current_balance', 'amount'])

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

export function buildExpiryPolicyPatch(policy, currentValues = {}) {
  const patch = { default_expiry_policy: policy }
  if (policy === 'After Duration') {
    if (Number(currentValues.default_expiry_value || 0) <= 0) {
      patch.default_expiry_value = 1
    }
    if (!['Days', 'Months', 'Years'].includes(currentValues.default_expiry_unit)) {
      patch.default_expiry_unit = 'Years'
    }
  }
  return patch
}

export function giftCardStatusKey(status) {
  return String(status || '').trim().toLowerCase()
}

export function sourceLabel(source) {
  return SOURCE_LABELS[source] ?? source ?? '—'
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

export function transactionTypeLabel(type) {
  return TRANSACTION_TYPE_LABELS[type] ?? type ?? '—'
}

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

export function localIsoDate(now = new Date()) {
  const year = now.getFullYear()
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function isScheduledFutureDate(sendToRecipient, sendOn, today = localIsoDate()) {
  const sendDate = String(sendOn ?? '').trim().slice(0, 10)
  return Boolean(sendToRecipient && /^\d{4}-\d{2}-\d{2}$/.test(sendDate) && sendDate > today)
}

export function describeIssueEmailDelivery(
  {
    customer,
    purchaserEmail,
    sendToRecipient,
    recipientEmail,
    sendOn,
    recipientEmailEnabled = true,
    issuedEmailEnabled = true,
  },
  formatDate,
  today = localIsoDate(),
) {
  const recipient = String(recipientEmail ?? '').trim()
  const purchaser = String(purchaserEmail ?? '').trim()
  const customerId = String(customer ?? '').trim()
  const sendDate = String(sendOn ?? '').trim().slice(0, 10)
  const canEmailRecipient = Boolean(recipientEmailEnabled ?? true)
  const canEmailCustomer = Boolean(issuedEmailEnabled ?? true)
  const isScheduledFuture = isScheduledFutureDate(sendToRecipient, sendDate, today)

  if (isScheduledFuture) {
    if (!canEmailRecipient) {
      return {
        mode: 'disabled',
        target: recipient,
        label: __(
          'Activates on {0}. Recipient emails are off in Email settings, so share the code manually.',
          [formatDate(sendDate)],
        ),
      }
    }
    return {
      mode: 'scheduled',
      target: recipient,
      label: recipient
        ? __('The gift card email will be sent to {0} on {1}.', [recipient, formatDate(sendDate)])
        : __('The gift card email will be sent on {0}.', [formatDate(sendDate)]),
    }
  }

  if (sendToRecipient) {
    if (!recipient) return { mode: 'hidden', target: '', label: '' }
    if (!canEmailRecipient) {
      return {
        mode: 'disabled',
        target: recipient,
        label: __('Gift card emails are off in Email settings, so share the code manually.'),
      }
    }
    return {
      mode: 'toggle',
      target: recipient,
      label: __('Email the code to {0}', [recipient]),
    }
  }

  if (purchaser) {
    if (!canEmailCustomer) {
      return {
        mode: 'disabled',
        target: purchaser,
        label: __('Gift card emails are off in Email settings, so share the code manually.'),
      }
    }
    return {
      mode: 'toggle',
      target: purchaser,
      label: __('Email the code to {0}', [purchaser]),
    }
  }

  if (customerId) {
    if (!canEmailCustomer) {
      return {
        mode: 'disabled',
        target: customerId,
        label: __('Gift card emails are off in Email settings, so share the code manually.'),
      }
    }
    return {
      mode: 'toggle',
      target: customerId,
      label: __('Email the code to the customer'),
    }
  }

  return { mode: 'hidden', target: '', label: '' }
}

export async function writeTextToClipboard(text, env = globalThis) {
  if (!text) return false
  const clipboard = env?.navigator?.clipboard
  if (clipboard && typeof clipboard.writeText === 'function') {
    try {
      await clipboard.writeText(text)
      return true
    } catch {
      // Fall through to execCommand when clipboard permissions are denied.
    }
  }
  const doc = env?.document
  if (!doc || typeof doc.execCommand !== 'function' || !doc.body) return false
  const textarea = doc.createElement('textarea')
  textarea.value = text
  textarea.setAttribute('readonly', '')
  textarea.style.position = 'fixed'
  textarea.style.opacity = '0'
  doc.body.appendChild(textarea)
  try {
    textarea.select()
    return Boolean(doc.execCommand('copy'))
  } catch {
    return false
  } finally {
    doc.body.removeChild(textarea)
  }
}

export function isExpiredBulkJobError(error) {
  if (!error) return false
  const status = Number(error.status ?? error.httpStatus ?? error.response?.status ?? 0)
  const type = String(error.exc_type ?? error.type ?? '')
  if (status === 401 || status === 403 || type === 'AuthenticationError' || type === 'PermissionError') {
    return false
  }
  if (status === 404 || type === 'DoesNotExistError') return true
  const message = String(error.message ?? (typeof error === 'string' ? error : ''))
  if (/^\s*DoesNotExistError\b/.test(message)) return true
  if (/\bsession\s+expired\b/i.test(message)) return false
  return /\b(?:expired|not\s+found)\b/i.test(message)
}

export function bulkProgressPercent(result) {
  const total = Number(result?.total || 0)
  if (total <= 0) return null
  const processed = Math.max(0, Number(result?.processed || 0))
  return Math.min(100, Math.round((processed / total) * 100))
}

export function canEditRecipient(card) {
  if (!card || card.status === 'Disabled') return false
  if (typeof card.can_edit_recipient === 'boolean') return card.can_edit_recipient
  return !card.notification_sent_at || card.delivery_status === 'failed'
}

export function canResendToRecipient(card) {
  return Boolean(card && card.status !== 'Disabled' && card.status !== 'Scheduled' && card.recipient_email)
}

export function canResendToCustomer(card) {
  return Boolean(card && card.status !== 'Disabled' && (card.purchaser_email || card.customer))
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

// Holds a newly issued plaintext code for one-time display and wipes it on close or reset.
export function createRevealState() {
  const card = ref(null)
  const code = ref(null)
  const emailWarning = ref(null)
  const hasCode = computed(() => Boolean(code.value))

  function show(result) {
    card.value = result?.gift_card ?? null
    code.value = result?.code ?? null
    emailWarning.value = result?.emailWarning ?? null
  }

  function clear() {
    card.value = null
    code.value = null
    emailWarning.value = null
  }

  return { card, code, emailWarning, hasCode, show, clear }
}

// Retains queued, disconnected, or undownloaded bulk batches across dialog close and reopen.
export function createBulkBatchState() {
  const result = ref(null)
  const activeJobToken = ref(null)
  const pollDisconnectError = ref('')
  const jobFailedError = ref('')
  const jobExpired = ref(false)
  const downloadConsumed = ref(false)

  function hasUndownloadedCsv() {
    return Boolean(
      result.value?.status === 'completed' &&
        result.value?.mode === 'generate' &&
        result.value?.download_token &&
        !downloadConsumed.value,
    )
  }

  function hasPending() {
    return Boolean(activeJobToken.value || hasUndownloadedCsv())
  }

  function shouldResumePolling() {
    return Boolean(activeJobToken.value && !pollDisconnectError.value && !jobExpired.value)
  }

  function clear() {
    result.value = null
    activeJobToken.value = null
    pollDisconnectError.value = ''
    jobFailedError.value = ''
    jobExpired.value = false
    downloadConsumed.value = false
  }

  return {
    result,
    activeJobToken,
    pollDisconnectError,
    jobFailedError,
    jobExpired,
    downloadConsumed,
    hasUndownloadedCsv,
    hasPending,
    shouldResumePolling,
    clear,
  }
}

export function validateIssueDraft(draft) {
  const errors = {}
  const amount = Number(draft.initialValue)
  if (!Number.isFinite(amount) || amount <= 0) {
    errors.initialValue = __('Enter an initial value greater than zero.')
  }
  if (draft.codeMode === 'custom') {
    const cleaned = String(draft.customCode ?? '').replace(/[\s-]+/g, '')
    if (cleaned.length < 8) {
      errors.customCode = __('Custom codes must be at least 8 characters.')
    }
  }
  if (draft.sendToRecipient) {
    const email = String(draft.recipientEmail ?? '').trim()
    if (!email || !email.includes('@')) {
      errors.recipientEmail = __('Enter a valid recipient email address.')
    }
  }
  return errors
}

export function buildIssuePayload(draft, idempotencyKey) {
  const sendToRecipient = Boolean(draft.sendToRecipient)
  const payload = {
    initial_value: Number(draft.initialValue),
    currency: draft.currency || undefined,
    code: draft.codeMode === 'custom' ? String(draft.customCode ?? '').trim() || undefined : undefined,
    customer: String(draft.customer ?? '').trim() || undefined,
    purchaser_email: String(draft.purchaserEmail ?? '').trim() || undefined,
    expires_on: String(draft.expiresOn ?? '').trim() || undefined,
    note: String(draft.note ?? '').trim() || undefined,
    send_to_recipient: sendToRecipient ? 1 : 0,
    idempotency_key: idempotencyKey || undefined,
  }
  if (sendToRecipient) {
    payload.recipient_name = String(draft.recipientName ?? '').trim() || undefined
    payload.recipient_email = String(draft.recipientEmail ?? '').trim() || undefined
    payload.recipient_message = String(draft.recipientMessage ?? '').trim() || undefined
    payload.send_on = String(draft.sendOn ?? '').trim() || undefined
    if (payload.send_on && draft.timezoneOffset != null) {
      payload.recipient_timezone_offset = Number(draft.timezoneOffset)
    }
  }
  return payload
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

export function canRecognizeCardBreakage(card) {
  if (!card) return false
  return Boolean(
    ['Expired', 'Disabled'].includes(card.status) &&
      Number(card.balance || 0) > 0 &&
      Number(card.reserved_amount || 0) === 0 &&
      !String(card.breakage_journal_entry ?? '').trim(),
  )
}

export function validateBulkGenerateDraft(draft) {
  const errors = {}
  const count = Number(draft.count)
  if (!Number.isInteger(count) || count < 1 || count > MAX_BULK_COUNT) {
    errors.count = __('Enter a whole number between 1 and {0}.', [MAX_BULK_COUNT])
  }
  const amount = Number(draft.initialValue)
  if (!Number.isFinite(amount) || amount <= 0) {
    errors.initialValue = __('Enter an initial value greater than zero.')
  }
  const rawPrefix = String(draft.codePrefix ?? '').trim()
  if (rawPrefix) {
    const cleaned = rawPrefix.replace(/[\s-]+/g, '').toUpperCase()
    if (cleaned.length > MAX_CODE_PREFIX_LENGTH) {
      errors.codePrefix = __('Code prefix cannot exceed {0} characters.', [MAX_CODE_PREFIX_LENGTH])
    } else if (!/^[A-Z0-9]+$/.test(cleaned)) {
      errors.codePrefix = __('Code prefix may contain only letters and numbers.')
    }
  }
  return errors
}

export function buildBulkGeneratePayload(draft) {
  return {
    mode: 'generate',
    count: Number(draft.count),
    initial_value: Number(draft.initialValue),
    currency: draft.currency || undefined,
    code_prefix: String(draft.codePrefix ?? '').trim() || undefined,
    expires_on: String(draft.expiresOn ?? '').trim() || undefined,
    note: String(draft.note ?? '').trim() || undefined,
    post_gl: draft.postGl ? 1 : 0,
  }
}

function splitCsvRow(line) {
  const cells = []
  let current = ''
  let inQuotes = false
  for (let index = 0; index < line.length; index += 1) {
    const char = line[index]
    if (char === '"') {
      if (inQuotes && line[index + 1] === '"') {
        current += '"'
        index += 1
      } else {
        inQuotes = !inQuotes
      }
    } else if (char === ',' && !inQuotes) {
      cells.push(current.trim())
      current = ''
    } else {
      current += char
    }
  }
  cells.push(current.trim())
  return cells
}

function normalizeCsvHeader(header) {
  return String(header ?? '')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
}

export function parseGiftCardCsvPreview(csvText) {
  const cleaned = String(csvText ?? '').replace(/^\uFEFF/, '')
  const lines = cleaned.split(/\r?\n/).filter((line) => line.trim() !== '')
  if (!lines.length) {
    return { rowCount: 0, headers: [], hasCodeColumn: false, hasBalanceColumn: false, missingColumns: ['code', 'balance'] }
  }
  const headers = splitCsvRow(lines[0]).map(normalizeCsvHeader)
  const hasCodeColumn = headers.some((header) => CSV_CODE_HEADERS.has(header))
  const hasBalanceColumn = headers.some((header) => CSV_BALANCE_HEADERS.has(header))
  const missingColumns = []
  if (!hasCodeColumn) missingColumns.push('code')
  if (!hasBalanceColumn) missingColumns.push('balance')
  return {
    rowCount: Math.max(lines.length - 1, 0),
    headers,
    hasCodeColumn,
    hasBalanceColumn,
    missingColumns,
  }
}

export function validateCsvImportDraft(draft) {
  const errors = {}
  const content = String(draft.csvContent ?? '').trim()
  if (!content) {
    errors.csvContent = __('Upload a CSV file or paste CSV rows to import.')
    return errors
  }
  const preview = parseGiftCardCsvPreview(content)
  if (preview.missingColumns.length) {
    errors.csvContent = __('CSV must include code and balance columns.')
    return errors
  }
  if (preview.rowCount < 1) {
    errors.csvContent = __('CSV must contain at least one gift card row.')
    return errors
  }
  if (preview.rowCount > MAX_BULK_COUNT) {
    errors.csvContent = __('CSV import cannot exceed {0} rows per upload.', [MAX_BULK_COUNT])
  }
  return errors
}

export function triggerCsvDownload(csvContent, filename) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([csvContent], { type: 'text/csv;charset=utf-8' }))
  link.download = filename || 'gift-cards.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
