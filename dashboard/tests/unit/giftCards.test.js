import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  EXPIRY_POLICY_OPTIONS,
  TRANSACTION_TYPE_LABELS,
  activeCustomerBalanceByCurrency,
  balanceBarWidthClass,
  balancePercent,
  buildBulkGeneratePayload,
  buildExpiryPolicyPatch,
  buildIssuePayload,
  buildRecipientUpdatePayload,
  bulkProgressPercent,
  canEditRecipient,
  canRecognizeCardBreakage,
  compactMaskedCode,
  createBulkBatchState,
  createRevealState,
  describeIssueEmailDelivery,
  formatOptionalLimit,
  giftCardMobileSubline,
  giftCardStatusKey,
  isExpiredBulkJobError,
  isScheduledFutureDate,
  parseDenominationsDraft,
  parseGiftCardCsvPreview,
  parseOptionalLimit,
  transactionTypeLabel,
  validateBulkGenerateDraft,
  validateCsvImportDraft,
  validateIssueDraft,
  writeTextToClipboard,
} from '../../src/data/giftCards.js'

test('one-time plaintext code reveal shows code once and wipes all secret state on clear', () => {
  const reveal = createRevealState()
  assert.equal(reveal.hasCode.value, false)
  assert.equal(reveal.code.value, null)
  assert.equal(reveal.card.value, null)

  reveal.show({
    gift_card: { name: 'GC-2026-00001', masked_code: '•••• •••• •••• 7K9P', balance: 500, currency: 'INR' },
    code: '7K9P-M4XQ-R8WT-7K9P',
    emailWarning: 'Email could not be sent.',
  })

  assert.equal(reveal.hasCode.value, true)
  assert.equal(reveal.code.value, '7K9P-M4XQ-R8WT-7K9P')
  assert.equal(reveal.card.value.name, 'GC-2026-00001')
  assert.equal(reveal.emailWarning.value, 'Email could not be sent.')

  // Closing or issuing another card must clear the plaintext code immediately.
  reveal.clear()
  assert.equal(reveal.hasCode.value, false)
  assert.equal(reveal.code.value, null)
  assert.equal(reveal.card.value, null)
  assert.equal(reveal.emailWarning.value, null)
})

test('validateIssueDraft enforces positive value, custom code length, and recipient email', () => {
  const missingValue = validateIssueDraft({
    initialValue: '',
    codeMode: 'auto',
    customCode: '',
    sendToRecipient: false,
    recipientEmail: '',
  })
  assert.ok(missingValue.initialValue)

  const shortCode = validateIssueDraft({
    initialValue: 100,
    codeMode: 'custom',
    customCode: 'ABC-12',
    sendToRecipient: false,
    recipientEmail: '',
  })
  assert.ok(shortCode.customCode)

  const missingRecipient = validateIssueDraft({
    initialValue: 100,
    codeMode: 'auto',
    customCode: '',
    sendToRecipient: true,
    recipientEmail: '   ',
  })
  assert.ok(missingRecipient.recipientEmail)

  const valid = validateIssueDraft({
    initialValue: '250.50',
    codeMode: 'custom',
    customCode: 'WELCOME-2026',
    sendToRecipient: true,
    recipientEmail: 'sam@example.com',
  })
  assert.deepEqual(valid, {})
})

test('buildIssuePayload formats custom code, recipient fields, and idempotency key cleanly', () => {
  const payload = buildIssuePayload(
    {
      initialValue: '150',
      currency: 'USD',
      codeMode: 'custom',
      customCode: '  promo-9999  ',
      customer: 'CUST-001',
      purchaserEmail: 'buyer@example.com',
      expiresOn: '2027-01-31',
      note: ' VIP goodwill ',
      sendToRecipient: true,
      recipientName: 'Sam',
      recipientEmail: 'sam@example.com',
      recipientMessage: 'Happy birthday!',
      sendOn: '2026-12-30',
      timezoneOffset: -330,
    },
    'idem-key-1',
  )

  assert.equal(payload.initial_value, 150)
  assert.equal(payload.currency, 'USD')
  assert.equal(payload.code, 'promo-9999')
  assert.equal(payload.customer, 'CUST-001')
  assert.equal(payload.purchaser_email, 'buyer@example.com')
  assert.equal(payload.expires_on, '2027-01-31')
  assert.equal(payload.note, 'VIP goodwill')
  assert.equal(payload.send_to_recipient, 1)
  assert.equal(payload.recipient_name, 'Sam')
  assert.equal(payload.recipient_email, 'sam@example.com')
  assert.equal(payload.recipient_message, 'Happy birthday!')
  assert.equal(payload.send_on, '2026-12-30')
  assert.equal(payload.recipient_timezone_offset, -330)
  assert.equal(payload.idempotency_key, 'idem-key-1')

  const autoPayload = buildIssuePayload(
    {
      initialValue: '50',
      currency: 'INR',
      codeMode: 'auto',
      customCode: 'IGNORED',
      customer: '',
      purchaserEmail: '',
      expiresOn: '',
      note: '',
      sendToRecipient: false,
    },
    'idem-key-2',
  )
  assert.equal(autoPayload.code, undefined)
  assert.equal(autoPayload.send_to_recipient, 0)
  assert.equal(autoPayload.recipient_email, undefined)
})

test('parseDenominationsDraft sorts, deduplicates, and rejects invalid rows', () => {
  assert.deepEqual(parseDenominationsDraft(['100', '25', '100', '50.5']), {
    amounts: [25, 50.5, 100],
    error: '',
  })

  const bad = parseDenominationsDraft(['50', '-10'])
  assert.ok(bad.error)

  const empty = parseDenominationsDraft(['', '  '])
  assert.ok(empty.error)
})

test('gift card view helpers compute status key, balance percent, recipient editability, and active balances', () => {
  assert.equal(giftCardStatusKey('Frozen'), 'frozen')
  assert.equal(giftCardStatusKey('Exhausted'), 'exhausted')
  assert.equal(balancePercent(75, 100), 75)
  assert.equal(balancePercent(120, 100), 100)
  assert.equal(balancePercent(0, 0), 0)

  assert.equal(canEditRecipient({ status: 'Active', notification_sent_at: null }), true)
  assert.equal(canEditRecipient({ status: 'Scheduled', notification_sent_at: null }), true)
  assert.equal(canEditRecipient({ status: 'Active', notification_sent_at: '2026-12-20 10:00:00' }), false)
  assert.equal(
    canEditRecipient({ status: 'Active', notification_sent_at: '2026-12-20 10:00:00', delivery_status: 'sent' }),
    false,
  )
  assert.equal(
    canEditRecipient({ status: 'Active', notification_sent_at: '2026-12-20 10:00:00', delivery_status: 'queued' }),
    false,
  )
  assert.equal(
    canEditRecipient({ status: 'Active', notification_sent_at: '2026-12-20 10:00:00', delivery_status: 'failed' }),
    true,
  )
  assert.equal(
    canEditRecipient({
      status: 'Active',
      notification_sent_at: '2026-12-20 10:00:00',
      delivery_status: 'failed',
      can_edit_recipient: false,
    }),
    false,
  )
  assert.equal(
    canEditRecipient({
      status: 'Active',
      notification_sent_at: '2026-12-20 10:00:00',
      delivery_status: 'failed',
      can_edit_recipient: true,
    }),
    true,
  )
  assert.equal(canEditRecipient({ status: 'Disabled', notification_sent_at: null }), false)
  assert.equal(
    canEditRecipient({ status: 'Disabled', notification_sent_at: '2026-12-20 10:00:00', delivery_status: 'failed' }),
    false,
  )

  const totals = activeCustomerBalanceByCurrency([
    { status: 'Active', balance: 400, currency: 'INR' },
    { status: 'Scheduled', balance: 200, currency: 'INR' },
    { status: 'Disabled', balance: 999, currency: 'INR' },
    { status: 'Expired', balance: 150, currency: 'INR' },
    { status: 'Active', balance: 50, currency: 'USD' },
  ])
  assert.deepEqual(totals, [
    { currency: 'INR', amount: 600 },
    { currency: 'USD', amount: 50 },
  ])
})

test('validateBulkGenerateDraft and buildBulkGeneratePayload enforce count, amount, and prefix bounds', () => {
  assert.ok(validateBulkGenerateDraft({ count: 0, initialValue: 100, codePrefix: '' }).count)
  assert.ok(validateBulkGenerateDraft({ count: 1001, initialValue: 100, codePrefix: '' }).count)
  assert.ok(validateBulkGenerateDraft({ count: 2.5, initialValue: 100, codePrefix: '' }).count)
  assert.ok(validateBulkGenerateDraft({ count: 10, initialValue: 0, codePrefix: '' }).initialValue)
  assert.ok(validateBulkGenerateDraft({ count: 10, initialValue: 50, codePrefix: 'BAD$!' }).codePrefix)
  assert.ok(validateBulkGenerateDraft({ count: 10, initialValue: 50, codePrefix: 'TOOLONGPREFIX' }).codePrefix)

  assert.deepEqual(
    validateBulkGenerateDraft({ count: '25', initialValue: '100', codePrefix: 'CORP-' }),
    {},
  )

  const payload = buildBulkGeneratePayload({
    count: '25',
    initialValue: '100',
    currency: 'INR',
    codePrefix: ' CORP- ',
    expiresOn: '2027-12-31',
    note: ' Corporate campaign ',
    postGl: true,
  })
  assert.deepEqual(payload, {
    mode: 'generate',
    count: 25,
    initial_value: 100,
    currency: 'INR',
    code_prefix: 'CORP-',
    expires_on: '2027-12-31',
    note: 'Corporate campaign',
    post_gl: 1,
  })
})

test('parseGiftCardCsvPreview and validateCsvImportDraft detect flexible headers and row counts', () => {
  const sample = [
    '\uFEFFGift Card Code,Remaining Balance,Currency,Note',
    'SHOP-1111-2222,120.50,INR,"Hello, world"',
    '',
    'SHOP-3333-4444,50,INR,Second card',
  ].join('\r\n')

  const preview = parseGiftCardCsvPreview(sample)
  assert.equal(preview.rowCount, 2)
  assert.equal(preview.hasCodeColumn, true)
  assert.equal(preview.hasBalanceColumn, true)
  assert.deepEqual(preview.missingColumns, [])
  assert.deepEqual(validateCsvImportDraft({ csvContent: sample }), {})

  const missingHeaders = parseGiftCardCsvPreview('email,amount\nfoo@example.com,50')
  assert.equal(missingHeaders.hasCodeColumn, false)
  assert.equal(missingHeaders.hasBalanceColumn, true)
  assert.deepEqual(missingHeaders.missingColumns, ['code'])
  assert.ok(validateCsvImportDraft({ csvContent: 'email,amount\nfoo@example.com,50' }).csvContent)
  assert.ok(validateCsvImportDraft({ csvContent: '   ' }).csvContent)
})

test('canRecognizeCardBreakage enables action only for unclosed Expired or Disabled cards with available balance', () => {
  assert.equal(
    canRecognizeCardBreakage({ status: 'Expired', balance: 150, reserved_amount: 0, breakage_journal_entry: null }),
    true,
  )
  assert.equal(
    canRecognizeCardBreakage({ status: 'Disabled', balance: 75, reserved_amount: 0, breakage_journal_entry: '' }),
    true,
  )
  assert.equal(
    canRecognizeCardBreakage({ status: 'Active', balance: 150, reserved_amount: 0, breakage_journal_entry: null }),
    false,
  )
  assert.equal(
    canRecognizeCardBreakage({ status: 'Expired', balance: 0, reserved_amount: 0, breakage_journal_entry: null }),
    false,
  )
  assert.equal(
    canRecognizeCardBreakage({ status: 'Expired', balance: 150, reserved_amount: 25, breakage_journal_entry: null }),
    false,
  )
  assert.equal(
    canRecognizeCardBreakage({ status: 'Disabled', balance: 150, reserved_amount: 0, breakage_journal_entry: 'ACC-JV-0001' }),
    false,
  )
})

test('buildExpiryPolicyPatch seeds duration defaults when switching Never to After Duration', () => {
  assert.deepEqual(
    buildExpiryPolicyPatch('After Duration', { default_expiry_value: 0, default_expiry_unit: '' }),
    {
      default_expiry_policy: 'After Duration',
      default_expiry_value: 1,
      default_expiry_unit: 'Years',
    },
  )
  assert.deepEqual(
    buildExpiryPolicyPatch('After Duration', { default_expiry_value: 6, default_expiry_unit: 'Months' }),
    { default_expiry_policy: 'After Duration' },
  )
  assert.deepEqual(
    buildExpiryPolicyPatch('Never', { default_expiry_value: 0, default_expiry_unit: '' }),
    { default_expiry_policy: 'Never' },
  )
})

test('buildRecipientUpdatePayload includes recipient_timezone_offset when send_on is set', () => {
  const scheduled = buildRecipientUpdatePayload(
    'GC-2026-00010',
    {
      email: 'sam@example.com',
      name: 'Sam',
      message: 'Enjoy!',
      sendOn: '2027-01-15',
    },
    -330,
  )
  assert.equal(scheduled.send_to_recipient, 1)
  assert.equal(scheduled.send_on, '2027-01-15')
  assert.equal(scheduled.recipient_timezone_offset, -330)

  const cleared = buildRecipientUpdatePayload(
    'GC-2026-00010',
    {
      email: 'sam@example.com',
      name: 'Sam',
      message: '',
      sendOn: '',
    },
    -330,
  )
  assert.equal(cleared.send_on, '')
  assert.equal('recipient_timezone_offset' in cleared, false)
})

test('compactMaskedCode formats every masked code as four dots, a space, and last four characters', () => {
  assert.equal(compactMaskedCode({ last_characters: '833M', masked_code: '•••• •••• •••• 833M' }), '•••• 833M')
  assert.equal(compactMaskedCode({ last_characters: '••••833M' }), '•••• 833M')
  assert.equal(compactMaskedCode({ last_characters: '••3M' }), '•••• 3M')
  assert.equal(compactMaskedCode({ last_characters: '••••', masked_code: '••••833M' }), '•••• 833M')
  assert.equal(compactMaskedCode({ masked_code: '•••• •••• •••• 2W6M' }), '•••• 2W6M')
  assert.equal(compactMaskedCode('••••833M'), '•••• 833M')
  assert.equal(compactMaskedCode('•••• •••• •••• 7K9P'), '•••• 7K9P')
  assert.equal(compactMaskedCode('•••• 9M2X'), '•••• 9M2X')
  assert.equal(compactMaskedCode('•••• •••• •••• ••••'), '••••')
  assert.equal(compactMaskedCode(null), '')
  assert.equal(compactMaskedCode(''), '')
})

test('balanceBarWidthClass maps balances to static Tailwind widths with a visible sliver for tiny positives', () => {
  assert.equal(balanceBarWidthClass(0, 500), 'w-0')
  assert.equal(balanceBarWidthClass(0, 0), 'w-0')
  assert.equal(balanceBarWidthClass(1, 1000), 'w-[5%]')
  assert.equal(balanceBarWidthClass(500, 1000), 'w-[50%]')
  assert.equal(balanceBarWidthClass(750, 1000), 'w-[75%]')
  assert.equal(balanceBarWidthClass(1000, 1000), 'w-full')
  assert.equal(balanceBarWidthClass(1250, 1000), 'w-full')
})

test('describeIssueEmailDelivery hides without a target, toggles for immediate sends, and stays honest for scheduled sends', () => {
  const formatDate = (iso) => `Date(${iso})`
  const today = '2026-12-24'

  assert.deepEqual(
    describeIssueEmailDelivery(
      { customer: '', purchaserEmail: '', sendToRecipient: false, recipientEmail: '', sendOn: '' },
      formatDate,
      today,
    ),
    { mode: 'hidden', target: '', label: '' },
  )
  assert.deepEqual(
    describeIssueEmailDelivery(
      { customer: 'CUST-1', purchaserEmail: '', sendToRecipient: true, recipientEmail: '', sendOn: '' },
      formatDate,
      today,
    ),
    { mode: 'hidden', target: '', label: '' },
  )
  assert.deepEqual(
    describeIssueEmailDelivery(
      { customer: 'CUST-1', purchaserEmail: '', sendToRecipient: false, recipientEmail: '', sendOn: '' },
      formatDate,
      today,
    ),
    { mode: 'toggle', target: 'CUST-1', label: 'Email the code to the customer' },
  )
  assert.deepEqual(
    describeIssueEmailDelivery(
      { customer: 'CUST-1', purchaserEmail: 'buyer@example.com', sendToRecipient: false, recipientEmail: '', sendOn: '' },
      formatDate,
      today,
    ),
    { mode: 'toggle', target: 'buyer@example.com', label: 'Email the code to buyer@example.com' },
  )
  assert.deepEqual(
    describeIssueEmailDelivery(
      { customer: '', purchaserEmail: '', sendToRecipient: true, recipientEmail: 'sam@example.com', sendOn: today },
      formatDate,
      today,
    ),
    { mode: 'toggle', target: 'sam@example.com', label: 'Email the code to sam@example.com' },
  )
  assert.deepEqual(
    describeIssueEmailDelivery(
      { customer: '', purchaserEmail: '', sendToRecipient: true, recipientEmail: 'sam@example.com', sendOn: '2026-12-30' },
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
      { customer: '', purchaserEmail: '', sendToRecipient: true, recipientEmail: '', sendOn: '2026-12-30' },
      formatDate,
      today,
    ),
    {
      mode: 'scheduled',
      target: '',
      label: 'The gift card email will be sent on Date(2026-12-30).',
    },
  )

  // Disabled recipient template: scheduled and immediate recipient sends show honest manual notices.
  assert.deepEqual(
    describeIssueEmailDelivery(
      {
        customer: '',
        purchaserEmail: '',
        sendToRecipient: true,
        recipientEmail: 'sam@example.com',
        sendOn: '2026-12-30',
        recipientEmailEnabled: false,
      },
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
      {
        customer: '',
        purchaserEmail: '',
        sendToRecipient: true,
        recipientEmail: 'sam@example.com',
        sendOn: '',
        recipientEmailEnabled: false,
      },
      formatDate,
      today,
    ),
    {
      mode: 'disabled',
      target: 'sam@example.com',
      label: 'Gift card emails are off in Email settings, so share the code manually.',
    },
  )
  assert.deepEqual(
    describeIssueEmailDelivery(
      {
        customer: '',
        purchaserEmail: 'buyer@example.com',
        sendToRecipient: false,
        recipientEmail: '',
        sendOn: '',
        issuedEmailEnabled: false,
      },
      formatDate,
      today,
    ),
    {
      mode: 'disabled',
      target: 'buyer@example.com',
      label: 'Gift card emails are off in Email settings, so share the code manually.',
    },
  )
  assert.deepEqual(
    describeIssueEmailDelivery(
      {
        customer: 'CUST-1',
        purchaserEmail: '',
        sendToRecipient: false,
        recipientEmail: '',
        sendOn: '',
        issuedEmailEnabled: false,
      },
      formatDate,
      today,
    ),
    {
      mode: 'disabled',
      target: 'CUST-1',
      label: 'Gift card emails are off in Email settings, so share the code manually.',
    },
  )
  // Without an email target, disabled templates stay hidden instead of showing a premature notice.
  assert.deepEqual(
    describeIssueEmailDelivery(
      {
        customer: '',
        purchaserEmail: '',
        sendToRecipient: false,
        recipientEmail: '',
        sendOn: '',
        recipientEmailEnabled: false,
        issuedEmailEnabled: false,
      },
      formatDate,
      today,
    ),
    { mode: 'hidden', target: '', label: '' },
  )
  assert.equal(isScheduledFutureDate(true, '2026-12-30', today), true)
  assert.equal(isScheduledFutureDate(true, today, today), false)
  assert.equal(isScheduledFutureDate(false, '2026-12-30', today), false)
})

test('isExpiredBulkJobError distinguishes expired or missing jobs from transient disconnect and auth errors', () => {
  assert.equal(isExpiredBulkJobError(null), false)
  assert.equal(isExpiredBulkJobError({ status: 404 }), true)
  assert.equal(isExpiredBulkJobError({ httpStatus: 404 }), true)
  assert.equal(isExpiredBulkJobError({ response: { status: 404 } }), true)
  assert.equal(isExpiredBulkJobError({ exc_type: 'DoesNotExistError' }), true)
  assert.equal(isExpiredBulkJobError({ type: 'DoesNotExistError' }), true)
  assert.equal(
    isExpiredBulkJobError(new Error('ValidationError: Bulk gift card job was not found or has expired.')),
    true,
  )
  assert.equal(isExpiredBulkJobError(new Error('DoesNotExistError: Job missing')), true)
  assert.equal(isExpiredBulkJobError({ message: 'Job status expired' }), true)
  assert.equal(isExpiredBulkJobError({ message: 'Batch not found' }), true)

  // Transient disconnects, server errors, and session expiry must remain reconnectable.
  assert.equal(isExpiredBulkJobError(new Error('Network timed out')), false)
  assert.equal(isExpiredBulkJobError(new TypeError('Failed to fetch')), false)
  assert.equal(isExpiredBulkJobError({ status: 503, message: 'Service Unavailable' }), false)
  assert.equal(isExpiredBulkJobError({ status: 401, message: 'Session expired' }), false)
  assert.equal(isExpiredBulkJobError({ type: 'AuthenticationError', message: 'Session expired' }), false)
  assert.equal(isExpiredBulkJobError({ status: 403, message: 'Permission denied' }), false)
})

test('unified balance vocabulary, expiry option copy, and mobileSubline source fallback stay consistent', () => {
  assert.equal(TRANSACTION_TYPE_LABELS.Credit, 'Balance added')
  assert.equal(transactionTypeLabel('Credit'), 'Balance added')
  assert.equal(EXPIRY_POLICY_OPTIONS[0].label, 'Never expires')

  const fmt = (value) => (value ? 'Dec 24' : '')
  assert.equal(
    giftCardMobileSubline({ name: 'GC-2026-00001', recipient_name: 'Amina Gift', source: 'Purchased', creation: '2026-12-24' }, fmt),
    'Amina Gift · Dec 24',
  )
  assert.equal(
    giftCardMobileSubline({ name: 'GC-2026-00002', customer_name: 'Priya', source: 'Manual', creation: '2026-12-24' }, fmt),
    'Priya · Dec 24',
  )
  assert.equal(
    giftCardMobileSubline({ name: 'GC-2026-00005', source: 'Manual', creation: '2026-12-24' }, fmt),
    'Manual · Dec 24',
  )
  assert.equal(
    giftCardMobileSubline({ name: 'GC-2026-00006', source: 'Purchased', creation: '2026-12-24' }, fmt),
    'Purchased · Dec 24',
  )
})

test('createBulkBatchState retains queued, disconnected, and undownloaded batches until resolved or cleared', () => {
  const batch = createBulkBatchState()
  assert.equal(batch.hasPending(), false)
  assert.equal(batch.shouldResumePolling(), false)

  // Queued / running job stays pending and resumes polling on reopen.
  batch.activeJobToken.value = 'tok-1'
  batch.result.value = { status: 'running', mode: 'generate' }
  assert.equal(batch.hasPending(), true)
  assert.equal(batch.shouldResumePolling(), true)

  // Poll disconnect keeps activeJobToken so reopen offers Reconnect without auto-looping.
  batch.pollDisconnectError.value = 'Timed out'
  assert.equal(batch.hasPending(), true)
  assert.equal(batch.shouldResumePolling(), false)

  // Completed generate batch with undownloaded CSV stays pending until downloaded.
  batch.activeJobToken.value = null
  batch.pollDisconnectError.value = ''
  batch.result.value = { status: 'completed', mode: 'generate', download_token: 'dl-1' }
  assert.equal(batch.hasUndownloadedCsv(), true)
  assert.equal(batch.hasPending(), true)

  batch.downloadConsumed.value = true
  assert.equal(batch.hasUndownloadedCsv(), false)
  assert.equal(batch.hasPending(), false)

  // Terminal CSV import does not stay pending after dismiss.
  batch.result.value = { status: 'completed', mode: 'import' }
  assert.equal(batch.hasPending(), false)

  // Terminal expired job clears polling resumption and resets cleanly via clear().
  batch.activeJobToken.value = 'tok-expired'
  batch.jobExpired.value = true
  assert.equal(batch.shouldResumePolling(), false)

  batch.clear()
  assert.equal(batch.result.value, null)
  assert.equal(batch.activeJobToken.value, null)
  assert.equal(batch.jobExpired.value, false)
})

test('formatOptionalLimit and parseOptionalLimit map zero and blank to No limit cleanly', () => {
  assert.equal(formatOptionalLimit(0), '')
  assert.equal(formatOptionalLimit(''), '')
  assert.equal(formatOptionalLimit(null), '')
  assert.equal(formatOptionalLimit(undefined), '')
  assert.equal(formatOptionalLimit('0'), '0')
  assert.equal(formatOptionalLimit(500), '500')

  assert.equal(parseOptionalLimit(''), 0)
  assert.equal(parseOptionalLimit('   '), 0)
  assert.equal(parseOptionalLimit('0'), 0)
  assert.equal(parseOptionalLimit('-25'), 0)
  assert.equal(parseOptionalLimit('250.5'), 250.5)
})

test('writeTextToClipboard checks clipboard and fallback outcomes before returning true', async () => {
  assert.equal(await writeTextToClipboard('', {}), false)

  let written = ''
  const modernOk = await writeTextToClipboard('ABCD-1234', {
    navigator: {
      clipboard: {
        async writeText(text) {
          written = text
        },
      },
    },
  })
  assert.equal(modernOk, true)
  assert.equal(written, 'ABCD-1234')

  const rejectedNoFallback = await writeTextToClipboard('ABCD-1234', {
    navigator: {
      clipboard: {
        async writeText() {
          throw new Error('Permission denied')
        },
      },
    },
  })
  assert.equal(rejectedNoFallback, false)

  const makeFakeDoc = (execResult) => {
    const appended = []
    return {
      appended,
      body: {
        appendChild(node) {
          appended.push(node)
        },
        removeChild(node) {
          const index = appended.indexOf(node)
          if (index >= 0) appended.splice(index, 1)
        },
      },
      createElement() {
        return {
          value: '',
          style: {},
          setAttribute() {},
          select() {},
        }
      },
      execCommand() {
        return execResult
      },
    }
  }

  const fallbackFalse = makeFakeDoc(false)
  assert.equal(
    await writeTextToClipboard('ABCD-1234', {
      navigator: { clipboard: { async writeText() { throw new Error('Denied') } } },
      document: fallbackFalse,
    }),
    false,
  )
  assert.equal(fallbackFalse.appended.length, 0)

  const fallbackTrue = makeFakeDoc(true)
  assert.equal(
    await writeTextToClipboard('ABCD-1234', {
      navigator: { clipboard: { async writeText() { throw new Error('Denied') } } },
      document: fallbackTrue,
    }),
    true,
  )
  assert.equal(fallbackTrue.appended.length, 0)
})

test('bulkProgressPercent returns null when total is missing or zero and computes clamped percentage otherwise', () => {
  assert.equal(bulkProgressPercent(null), null)
  assert.equal(bulkProgressPercent({ total: 0, processed: 0 }), null)
  assert.equal(bulkProgressPercent({ processed: 5 }), null)
  assert.equal(bulkProgressPercent({ total: 200, processed: 0 }), 0)
  assert.equal(bulkProgressPercent({ total: 200, processed: 50 }), 25)
  assert.equal(bulkProgressPercent({ total: 200, processed: 250 }), 100)
})
