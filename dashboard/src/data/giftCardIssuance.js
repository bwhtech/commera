import { computed, reactive, ref } from 'vue'
import { __ } from './translation.js'

const COPY_FEEDBACK_MS = 2000

export function createGiftCardIssuanceController({
  transport,
  clipboard = { writeText: writeTextToClipboard },
  schedule = (fn, ms) => setTimeout(fn, ms),
  clearSchedule = (id) => clearTimeout(id),
  nextRequestKey = fallbackRequestKey,
  getTimezoneOffset = () => new Date().getTimezoneOffset(),
  getToday = () => localIsoDate(),
  defaultCurrency = 'INR',
  defaultCustomer = () => '',
  onIssued = null,
  onCopied = null,
} = {}) {
  function blankDraft() {
    return {
      initialValue: '',
      currency: defaultCurrency,
      codeMode: 'auto',
      customCode: '',
      customer: defaultCustomer() || '',
      purchaserEmail: '',
      sendToRecipient: false,
      recipientName: '',
      recipientEmail: '',
      recipientMessage: '',
      sendOn: '',
      expiresOn: '',
      note: '',
      sendEmail: true,
    }
  }

  const draft = reactive(blankDraft())
  const errors = ref({})
  const requestKey = ref(nextRequestKey())
  const submitting = ref(false)

  const revealedCard = ref(null)
  const revealedCode = ref(null)
  const emailWarning = ref(null)
  const hasCode = computed(() => Boolean(revealedCode.value))

  const copied = ref(false)
  const copyFailed = ref(false)
  let copiedTimer = null

  const isScheduled = computed(() => isScheduledFutureDate(draft.sendToRecipient, draft.sendOn, getToday()))

  function clearCopyFeedback() {
    if (copiedTimer !== null) {
      clearSchedule(copiedTimer)
      copiedTimer = null
    }
    copied.value = false
    copyFailed.value = false
  }

  function clearReveal() {
    revealedCard.value = null
    revealedCode.value = null
    emailWarning.value = null
  }

  function setCustomCodeMode(enabled) {
    draft.codeMode = enabled ? 'custom' : 'auto'
    if (!enabled) {
      draft.customCode = ''
      if (errors.value.customCode) {
        const next = { ...errors.value }
        delete next.customCode
        errors.value = next
      }
    }
  }

  function reset() {
    Object.assign(draft, blankDraft())
    errors.value = {}
    requestKey.value = nextRequestKey()
    clearCopyFeedback()
    clearReveal()
  }

  function close() {
    clearCopyFeedback()
    clearReveal()
  }

  function emailDelivery({ recipientEmailEnabled = true, issuedEmailEnabled = true } = {}, formatDate) {
    return describeIssueEmailDelivery(
      {
        customer: draft.customer,
        purchaserEmail: draft.purchaserEmail,
        sendToRecipient: draft.sendToRecipient,
        recipientEmail: draft.recipientEmail,
        sendOn: draft.sendOn,
        recipientEmailEnabled,
        issuedEmailEnabled,
      },
      formatDate,
      getToday(),
    )
  }

  async function submit({ recipientEmailEnabled = true, issuedEmailEnabled = true } = {}) {
    if (submitting.value) return false
    const nextErrors = validateIssueDraft(draft)
    errors.value = nextErrors
    if (Object.keys(nextErrors).length) return false

    const delivery = emailDelivery({ recipientEmailEnabled, issuedEmailEnabled }, (value) => value)
    const shouldSendEmail = delivery.mode === 'toggle' && Boolean(draft.sendEmail)

    submitting.value = true
    try {
      const payload = buildIssuePayload(
        { ...draft, timezoneOffset: getTimezoneOffset() },
        requestKey.value,
        { sendEmail: shouldSendEmail },
      )
      const response = await transport.issue(payload)
      if (!response) return false
      revealedCard.value = response.gift_card ?? null
      revealedCode.value = response.code ?? null
      emailWarning.value = response.email_warning ?? null
      onIssued?.(response.gift_card)
      return true
    } finally {
      submitting.value = false
    }
  }

  async function copyCode() {
    if (!revealedCode.value) return false
    copyFailed.value = false
    const ok = await clipboard.writeText(revealedCode.value)
    if (!ok) {
      copied.value = false
      copyFailed.value = true
      return false
    }
    copied.value = true
    if (copiedTimer !== null) clearSchedule(copiedTimer)
    copiedTimer = schedule(() => {
      copied.value = false
      copiedTimer = null
    }, COPY_FEEDBACK_MS)
    onCopied?.()
    return true
  }

  return {
    draft,
    errors,
    requestKey,
    submitting,
    revealedCard,
    revealedCode,
    emailWarning,
    hasCode,
    copied,
    copyFailed,
    isScheduled,
    setCustomCodeMode,
    emailDelivery,
    reset,
    close,
    clearCopyFeedback,
    submit,
    copyCode,
  }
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

  if (isScheduledFutureDate(sendToRecipient, sendDate, today)) {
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
    if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      errors.recipientEmail = __('Enter a valid recipient email address.')
    }
    if (draft.sendOn && draft.expiresOn && String(draft.sendOn) > String(draft.expiresOn)) {
      errors.sendOn = __('Send date cannot be after the expiry date.')
    }
  }
  const purchaserEmail = String(draft.purchaserEmail ?? '').trim()
  if (purchaserEmail && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(purchaserEmail)) {
    errors.purchaserEmail = __('Enter a valid purchaser email address.')
  }
  return errors
}

export function buildIssuePayload(draft, idempotencyKey, { sendEmail = false } = {}) {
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
    send_email: sendEmail ? 1 : 0,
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

function fallbackRequestKey() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) =>
    byte.toString(16).padStart(2, '0'),
  ).join('')
}
