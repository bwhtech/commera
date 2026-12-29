import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  buildIssuePayload,
  createGiftCardIssuanceController,
  describeIssueEmailDelivery,
  isScheduledFutureDate,
  validateIssueDraft,
  writeTextToClipboard,
} from '../../src/data/giftCardIssuance.js'

function createFakeClock() {
  let nextId = 1
  const timers = new Map()
  return {
    schedule(fn, ms) {
      const id = nextId++
      timers.set(id, { fn, ms })
      return id
    },
    clearSchedule(id) {
      timers.delete(id)
    },
    flushAll() {
      for (const [id, { fn }] of [...timers.entries()]) {
        timers.delete(id)
        fn()
      }
    },
  }
}

test('issuance controller submits in one request with send_email, reveals code once, and wipes secret on close/reset', async () => {
  const clock = createFakeClock()
  const payloads = []
  const issuedCards = []
  let keyCounter = 0

  const controller = createGiftCardIssuanceController({
    defaultCurrency: 'USD',
    defaultCustomer: () => 'CUST-001',
    nextRequestKey: () => `idem-${++keyCounter}`,
    getTimezoneOffset: () => -330,
    getToday: () => '2026-12-24',
    schedule: clock.schedule,
    clearSchedule: clock.clearSchedule,
    onIssued: (card) => issuedCards.push(card),
    transport: {
      async issue(payload) {
        payloads.push(payload)
        return {
          gift_card: { name: 'GC-2026-00001', status: 'Active', initial_value: 150, currency: 'USD' },
          code: '7K9P-M4XQ-R8WT-3V2N',
          email_warning: 'Outgoing mail server unavailable.',
        }
      },
    },
  })

  // Missing initial value fails validation without calling transport.
  assert.equal(await controller.submit(), false)
  assert.ok(controller.errors.value.initialValue)
  assert.equal(payloads.length, 0)

  controller.draft.initialValue = '150'
  controller.draft.sendToRecipient = true
  controller.draft.recipientName = 'Sam'
  controller.draft.recipientEmail = 'sam@example.com'
  controller.draft.sendEmail = true

  assert.equal(await controller.submit({ recipientEmailEnabled: true, issuedEmailEnabled: true }), true)
  assert.equal(payloads.length, 1)
  assert.equal(payloads[0].send_email, 1)
  assert.equal(payloads[0].idempotency_key, 'idem-1')
  assert.equal(payloads[0].recipient_email, 'sam@example.com')
  assert.equal(controller.hasCode.value, true)
  assert.equal(controller.revealedCode.value, '7K9P-M4XQ-R8WT-3V2N')
  assert.equal(controller.emailWarning.value, 'Outgoing mail server unavailable.')
  assert.equal(issuedCards.length, 1)

  // Closing immediately wipes the plaintext secret.
  controller.close()
  assert.equal(controller.hasCode.value, false)
  assert.equal(controller.revealedCode.value, null)
  assert.equal(controller.revealedCard.value, null)
  assert.equal(controller.emailWarning.value, null)

  // Reset rotates the idempotency key and restores defaults.
  controller.reset()
  assert.equal(controller.requestKey.value, 'idem-2')
  assert.equal(controller.draft.customer, 'CUST-001')
  assert.equal(controller.draft.initialValue, '')
})

test('issuance controller sets send_email=0 for scheduled dates or disabled templates and handles clipboard feedback', async () => {
  const clock = createFakeClock()
  const payloads = []
  let clipboardOk = true
  let copiedNotifications = 0
  const copiedValues = []

  const controller = createGiftCardIssuanceController({
    getTimezoneOffset: () => -330,
    getToday: () => '2026-12-24',
    schedule: clock.schedule,
    clearSchedule: clock.clearSchedule,
    clipboard: {
      async writeText(text) {
        copiedValues.push(text)
        return clipboardOk
      },
    },
    onCopied: () => {
      copiedNotifications += 1
    },
    transport: {
      async issue(payload) {
        payloads.push(payload)
        return {
          gift_card: { name: 'GC-2026-00002', status: 'Scheduled', initial_value: 100, currency: 'INR' },
          code: 'ABCD-1234-EFGH-5678',
          email_warning: null,
        }
      },
    },
  })

  controller.draft.initialValue = '100'
  controller.draft.sendToRecipient = true
  controller.draft.recipientEmail = 'sam@example.com'
  controller.draft.sendOn = '2026-12-30'
  assert.equal(controller.isScheduled.value, true)

  assert.equal(await controller.submit({ recipientEmailEnabled: true }), true)
  assert.equal(payloads[0].send_email, 0)
  assert.equal(payloads[0].recipient_timezone_offset, -330)

  // Copy success sets copied and resets via fake clock.
  assert.equal(await controller.copyCode(), true)
  assert.deepEqual(copiedValues, ['ABCD-1234-EFGH-5678'])
  assert.equal(controller.copied.value, true)
  assert.equal(controller.copyFailed.value, false)
  assert.equal(copiedNotifications, 1)

  clock.flushAll()
  assert.equal(controller.copied.value, false)

  // Copy failure exposes inline fallback notice.
  clipboardOk = false
  assert.equal(await controller.copyCode(), false)
  assert.equal(controller.copied.value, false)
  assert.equal(controller.copyFailed.value, true)
})

test('describeIssueEmailDelivery covers hidden, toggle, scheduled, and disabled template modes', () => {
  const formatDate = (iso) => `Date(${iso})`
  const today = '2026-12-24'

  assert.equal(
    describeIssueEmailDelivery({ sendToRecipient: false, customer: '', purchaserEmail: '' }, formatDate, today).mode,
    'hidden',
  )
  assert.deepEqual(
    describeIssueEmailDelivery(
      { sendToRecipient: true, recipientEmail: 'sam@example.com', sendOn: '2026-12-30', recipientEmailEnabled: false },
      formatDate,
      today,
    ),
    {
      mode: 'disabled',
      target: 'sam@example.com',
      label: 'Activates on Date(2026-12-30). Recipient emails are off in Email settings, so share the code manually.',
    },
  )
  assert.deepEqual(
    describeIssueEmailDelivery(
      { sendToRecipient: true, recipientEmail: 'sam@example.com', sendOn: '2026-12-30', recipientEmailEnabled: true },
      formatDate,
      today,
    ),
    {
      mode: 'scheduled',
      target: 'sam@example.com',
      label: 'The gift card email will be sent to sam@example.com on Date(2026-12-30).',
    },
  )
  assert.deepEqual(
    describeIssueEmailDelivery(
      { sendToRecipient: false, purchaserEmail: 'buyer@example.com', issuedEmailEnabled: true },
      formatDate,
      today,
    ),
    {
      mode: 'toggle',
      target: 'buyer@example.com',
      label: 'Email the code to buyer@example.com',
    },
  )
  assert.equal(isScheduledFutureDate(true, '2026-12-30', today), true)
  assert.equal(isScheduledFutureDate(true, today, today), false)
})

test('validateIssueDraft, buildIssuePayload, and writeTextToClipboard enforce invariants', async () => {
  assert.ok(validateIssueDraft({ initialValue: 100, codeMode: 'custom', customCode: 'ABC-12' }).customCode)
  assert.ok(validateIssueDraft({ initialValue: 100, sendToRecipient: true, recipientEmail: 'bad' }).recipientEmail)
  assert.deepEqual(
    validateIssueDraft({ initialValue: 200, codeMode: 'custom', customCode: 'WELCOME-2026', sendToRecipient: false }),
    {},
  )

  const payload = buildIssuePayload(
    { initialValue: '50', currency: 'INR', codeMode: 'auto', customCode: 'IGNORED', sendToRecipient: false },
    'idem-key',
    { sendEmail: true },
  )
  assert.equal(payload.code, undefined)
  assert.equal(payload.send_email, 1)
  assert.equal(payload.idempotency_key, 'idem-key')

  assert.equal(await writeTextToClipboard('', {}), false)
  let written = ''
  assert.equal(
    await writeTextToClipboard('ABCD-1234', {
      navigator: { clipboard: { async writeText(value) { written = value } } },
    }),
    true,
  )
  assert.equal(written, 'ABCD-1234')
})
