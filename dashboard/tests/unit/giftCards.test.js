import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  EXPIRY_POLICY_OPTIONS,
  TRANSACTION_TYPE_LABELS,
  activeCustomerBalanceByCurrency,
  balanceBarWidthClass,
  balancePercent,
  buildRecipientUpdatePayload,
  cardCapabilities,
  compactMaskedCode,
  describeCardDelivery,
  formatOptionalLimit,
  giftCardMobileSubline,
  giftCardStatusKey,
  parseDenominationsDraft,
  parseOptionalLimit,
  transactionTypeLabel,
} from '../../src/data/giftCards.js'

test('cardCapabilities consumes authoritative server capabilities and falls back cleanly on partial objects', () => {
  const fromServer = cardCapabilities({
    status: 'Active',
    capabilities: {
      can_edit_card: true,
      can_edit_recipient: false,
      can_resend_recipient: true,
      can_resend_customer: false,
      can_credit: true,
      can_debit: false,
      can_freeze: true,
      can_unfreeze: false,
      can_disable: false,
      can_recognize_breakage: false,
    },
  })
  assert.equal(fromServer.canEditCard, true)
  assert.equal(fromServer.canEditRecipient, false)
  assert.equal(fromServer.canResendRecipient, true)
  assert.equal(fromServer.canDebit, false)
  assert.equal(fromServer.canDisable, false)

  const expiredFallback = cardCapabilities({
    status: 'Expired',
    balance: 150,
    reserved_amount: 0,
    breakage_journal_entry: null,
  })
  assert.equal(expiredFallback.canCredit, false)
  assert.equal(expiredFallback.canDebit, false)
  assert.equal(expiredFallback.canRecognizeBreakage, true)

  const disabledWithBreakage = cardCapabilities({
    status: 'Disabled',
    balance: 150,
    reserved_amount: 0,
    breakage_journal_entry: 'ACC-JV-0001',
  })
  assert.equal(disabledWithBreakage.canEditCard, false)
  assert.equal(disabledWithBreakage.canEditRecipient, false)
  assert.equal(disabledWithBreakage.canRecognizeBreakage, false)
})

test('describeCardDelivery returns unified badge, copy, and error flag across all delivery states', () => {
  const formatters = {
    shortDateTime: (v) => `DT(${v})`,
    longDate: (v) => `D(${v})`,
  }

  const queued = describeCardDelivery({ delivery_status: 'queued' }, formatters)
  assert.deepEqual(queued.badge, { label: 'Sending shortly', theme: 'amber' })
  assert.equal(queued.isError, false)

  const editableFailed = describeCardDelivery(
    { delivery_status: 'failed' },
    { ...formatters, canEditRecipient: true },
  )
  assert.deepEqual(editableFailed.badge, { label: 'Delivery failed', theme: 'red' })
  assert.equal(editableFailed.isError, true)
  assert.match(editableFailed.recipientText, /Edit the recipient email/)

  const resendFailed = describeCardDelivery(
    { delivery_status: 'resend_failed', notification_delivered_at: '2026-12-24 10:05:00' },
    formatters,
  )
  assert.deepEqual(resendFailed.badge, { label: 'Resend failed', theme: 'red' })
  assert.equal(resendFailed.isError, true)
  assert.match(resendFailed.recipientText, /Sent DT\(2026-12-24 10:05:00\)\. Latest resend failed\./)

  const scheduled = describeCardDelivery(
    { status: 'Scheduled', send_on: '2026-12-30' },
    formatters,
  )
  assert.deepEqual(scheduled.badge, { label: 'Scheduled', theme: 'blue' })
  assert.equal(scheduled.recipientText, 'Scheduled for D(2026-12-30)')
})

test('compactMaskedCode normalizes every masked representation to four dots and last four characters', () => {
  assert.equal(compactMaskedCode({ last_characters: '833M', masked_code: '•••• •••• •••• 833M' }), '•••• 833M')
  assert.equal(compactMaskedCode({ last_characters: '••••', masked_code: '••••833M' }), '•••• 833M')
  assert.equal(compactMaskedCode('•••• •••• •••• 7K9P'), '•••• 7K9P')
  assert.equal(compactMaskedCode('•••• •••• •••• ••••'), '••••')
  assert.equal(compactMaskedCode(null), '')
})

test('balance helpers, limit formatting, denominations, and recipient update payload enforce domain rules', () => {
  assert.equal(giftCardStatusKey('Frozen'), 'frozen')
  assert.equal(TRANSACTION_TYPE_LABELS.Credit, 'Balance added')
  assert.equal(transactionTypeLabel('Credit'), 'Balance added')
  assert.equal(EXPIRY_POLICY_OPTIONS[0].label, 'Never expires')

  assert.equal(balancePercent(75, 100), 75)
  assert.equal(balanceBarWidthClass(0, 500), 'w-0')
  assert.equal(balanceBarWidthClass(1, 1000), 'w-[5%]')
  assert.equal(balanceBarWidthClass(500, 1000), 'w-[50%]')
  assert.equal(balanceBarWidthClass(1000, 1000), 'w-full')

  assert.equal(formatOptionalLimit(0), '')
  assert.equal(formatOptionalLimit(500), '500')
  assert.equal(parseOptionalLimit(''), 0)
  assert.equal(parseOptionalLimit('-25'), 0)
  assert.equal(parseOptionalLimit('250.5'), 250.5)

  assert.deepEqual(parseDenominationsDraft(['100', '25', '100', '50.5']), {
    amounts: [25, 50.5, 100],
    error: '',
  })
  assert.ok(parseDenominationsDraft(['50', '-10']).error)

  const scheduled = buildRecipientUpdatePayload(
    'GC-2026-00010',
    { email: 'sam@example.com', name: 'Sam', message: 'Enjoy!', sendOn: '2027-01-15' },
    -330,
  )
  assert.equal(scheduled.send_to_recipient, 1)
  assert.equal(scheduled.recipient_timezone_offset, -330)

  const immediate = buildRecipientUpdatePayload(
    'GC-2026-00010',
    { email: 'sam@example.com', name: 'Sam', message: '', sendOn: '' },
    -330,
  )
  assert.equal('recipient_timezone_offset' in immediate, false)

  assert.equal(
    giftCardMobileSubline({ name: 'GC-1', source: 'Manual', creation: '2026-12-24' }, () => 'Dec 24'),
    'Manual · Dec 24',
  )
  assert.deepEqual(
    activeCustomerBalanceByCurrency([
      { status: 'Active', balance: 400, currency: 'INR' },
      { status: 'Scheduled', balance: 200, currency: 'INR' },
      { status: 'Disabled', balance: 999, currency: 'INR' },
      { status: 'Active', balance: 50, currency: 'USD' },
    ]),
    [
      { currency: 'INR', amount: 600 },
      { currency: 'USD', amount: 50 },
    ],
  )
})
