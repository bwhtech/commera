import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  BULK_CSV_SAMPLE,
  bulkProgressPercent,
  createBulkBatchState,
  createBulkGiftCardBatchController,
  isExpiredBulkJobError,
  parseGiftCardCsvPreview,
  validateBulkGenerateDraft,
  validateCsvImportDraft,
} from '../../src/data/bulkGiftCardBatch.js'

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
    pendingCount() {
      return timers.size
    },
    async flushNext() {
      const first = timers.entries().next()
      if (first.done) return false
      const [id, { fn }] = first.value
      timers.delete(id)
      await fn()
      return true
    },
  }
}

function countingKeys() {
  let next = 1
  return () => `key-${next++}`
}

test('a generated CSV stays downloadable across close/reopen until the merchant confirms it is saved', async () => {
  const clock = createFakeClock()
  const submitted = []
  const downloaded = []
  const completed = []
  const confirmed = []
  const sharedState = createBulkBatchState()

  const controller = createBulkGiftCardBatchController({
    nextRequestKey: countingKeys(),
    state: sharedState,
    defaultCurrency: 'INR',
    schedule: clock.schedule,
    clearSchedule: clock.clearSchedule,
    downloadCsv: (csv, filename) => downloaded.push({ csv, filename }),
    onCompleted: (result) => completed.push(result),
    transport: {
      async submitBatch(payload) {
        submitted.push(payload)
        return {
          status: 'completed',
          mode: 'generate',
          created_count: 10,
          total_amount: 5000,
          currency: 'INR',
          download_token: 'dl-once-1',
        }
      },
      async fetchJob() {
        throw new Error('unexpected poll')
      },
      async downloadCsv(token) {
        return { csv: `code,balance\nGC-1,500\n#token=${token}`, filename: 'batch.csv' }
      },
      async confirmCsvDownload(token) {
        confirmed.push(token)
        return confirmed.length > 1 ? { cleared: true } : null
      },
    },
  })

  // Validation blocks empty value.
  assert.equal(await controller.submit(), false)
  assert.ok(controller.errors.value.initialValue)
  assert.equal(submitted.length, 0)

  controller.generateDraft.count = '10'
  controller.generateDraft.initialValue = '500'
  controller.generateDraft.codePrefix = ' CORP '
  assert.equal(controller.batchTotalPreview.value, 5000)

  assert.equal(await controller.submit(), true)
  assert.equal(submitted.length, 1)
  assert.deepEqual(submitted[0], {
    mode: 'generate',
    count: 10,
    initial_value: 500,
    currency: 'INR',
    code_prefix: 'CORP',
    expires_on: undefined,
    note: undefined,
    post_gl: 1,
    request_key: 'key-1',
  })
  assert.equal(completed.length, 1)
  assert.equal(controller.hasUnclearedCsv.value, true)

  // Closing and reopening preserves the unconfirmed CSV batch.
  controller.onClose()
  controller.onOpen()
  assert.equal(controller.result.value?.download_token, 'dl-once-1')

  // Requesting a new batch asks for discard confirmation before wiping the CSV.
  controller.requestStartAnotherBatch()
  assert.equal(controller.confirmingDiscardCsv.value, true)
  assert.equal(controller.result.value?.download_token, 'dl-once-1')

  // A download closes the discard question but keeps the CSV available.
  assert.equal(await controller.downloadGeneratedCsv(), true)
  assert.equal(downloaded[0].filename, 'batch.csv')
  assert.equal(controller.csvDownloaded.value, true)
  assert.equal(controller.hasUnclearedCsv.value, true)
  assert.equal(controller.confirmingDiscardCsv.value, false)

  // The browser may have blocked the file, so the merchant can download it again, even after a reopen.
  controller.onClose()
  controller.onOpen()
  assert.equal(await controller.downloadGeneratedCsv(), true)
  assert.equal(downloaded.length, 2)
  assert.deepEqual(confirmed, [])

  // A failed confirmation keeps the CSV; a successful one clears it.
  assert.equal(await controller.confirmCsvSaved(), false)
  assert.equal(controller.hasUnclearedCsv.value, true)
  assert.equal(await controller.confirmCsvSaved(), true)
  assert.deepEqual(confirmed, ['dl-once-1', 'dl-once-1'])
  assert.equal(controller.csvCleared.value, true)
  assert.equal(controller.hasUnclearedCsv.value, false)
  assert.equal(await controller.downloadGeneratedCsv(), false)
  assert.equal(downloaded.length, 2)

  // Starting another batch now resets immediately.
  controller.requestStartAnotherBatch()
  assert.equal(controller.result.value, null)
})

test('discarding an unconfirmed CSV clears it on the server and starts a blank batch, even when the server fails', async () => {
  for (const answer of [{ cleared: true }, null]) {
    const confirmed = []
    const controller = createBulkGiftCardBatchController({
      nextRequestKey: countingKeys(),
      transport: {
        submitBatch: async () => ({ status: 'completed', mode: 'generate', created_count: 10, download_token: 'dl-2' }),
        async confirmCsvDownload(token) {
          confirmed.push(token)
          return answer
        },
      },
    })
    controller.generateDraft.initialValue = '500'
    await controller.submit()
    controller.requestStartAnotherBatch()
    assert.equal(controller.confirmingDiscardCsv.value, true)

    await controller.discardCsv()
    assert.deepEqual(confirmed, ['dl-2'])
    assert.equal(controller.result.value, null)
    assert.equal(controller.confirmingDiscardCsv.value, false)
    assert.equal(controller.generateDraft.initialValue, '')
  }
})

test('a retry reuses its request key; an accepted batch, a mode change, and a reset each start a new one', async () => {
  const keys = []
  const answers = [null, null, { status: 'completed', mode: 'generate', created_count: 10 }]
  const controller = createBulkGiftCardBatchController({
    nextRequestKey: countingKeys(),
    transport: {
      async submitBatch(payload) {
        keys.push(payload.request_key)
        return answers.shift() ?? null
      },
    },
  })
  controller.generateDraft.initialValue = '500'

  assert.equal(await controller.submit(), false)
  assert.equal(await controller.submit(), false)
  assert.equal(await controller.submit(), true)
  assert.deepEqual(keys, ['key-1', 'key-1', 'key-1'])

  // The accepted batch used its key up, so the next submit is a new batch.
  await controller.submit()
  assert.equal(keys.at(-1), 'key-2')

  controller.setMode('generate')
  assert.equal(controller.requestKey.value, 'key-2')
  controller.setMode('import')
  assert.equal(controller.requestKey.value, 'key-3')
  controller.applyCsvFile('cards.csv', BULK_CSV_SAMPLE)
  await controller.submit()
  assert.equal(keys.at(-1), 'key-3')

  controller.resetAll()
  assert.equal(controller.requestKey.value, 'key-4')
})

test('async batch polls with fake clock, recovers from transient disconnect across close/reopen, and stops on completion', async () => {
  const clock = createFakeClock()
  const completed = []
  const polls = [
    () => Promise.resolve({ status: 'running', mode: 'generate', total: 100, processed: 40 }),
    () => Promise.reject(new Error('Network timed out')),
    () =>
      Promise.resolve({
        status: 'completed',
        mode: 'generate',
        total: 100,
        processed: 100,
        created_count: 100,
        download_token: 'dl-async-1',
      }),
  ]

  const controller = createBulkGiftCardBatchController({
    nextRequestKey: countingKeys(),
    schedule: clock.schedule,
    clearSchedule: clock.clearSchedule,
    onCompleted: (state) => completed.push(state),
    transport: {
      async submitBatch() {
        return { status: 'queued', mode: 'generate', job_token: 'job-42', total: 100, processed: 0 }
      },
      async fetchJob(token) {
        assert.equal(token, 'job-42')
        return polls.shift()()
      },
      async downloadCsv() {
        return null
      },
    },
  })

  controller.generateDraft.count = '100'
  controller.generateDraft.initialValue = '50'
  assert.equal(await controller.submit(), true)
  assert.equal(controller.polling.value, true)
  assert.equal(controller.activeJobToken.value, 'job-42')
  assert.equal(clock.pendingCount(), 1)

  // First tick: running at 40%.
  await clock.flushNext()
  assert.equal(controller.progressPercent.value, 40)
  assert.equal(controller.polling.value, true)

  // Second tick: transient network failure keeps token for manual reconnect.
  await clock.flushNext()
  assert.equal(controller.polling.value, false)
  assert.equal(controller.activeJobToken.value, 'job-42')
  assert.equal(controller.pollDisconnectError.value, 'Network timed out')
  assert.equal(clock.pendingCount(), 0)

  // Reopening preserves disconnected state without auto-looping.
  controller.onClose()
  controller.onOpen()
  assert.equal(controller.activeJobToken.value, 'job-42')
  assert.equal(controller.pollDisconnectError.value, 'Network timed out')
  assert.equal(controller.polling.value, false)

  // Manual reconnect polls immediately and settles completed state.
  await controller.reconnect()
  assert.equal(controller.polling.value, false)
  assert.equal(controller.activeJobToken.value, null)
  assert.equal(controller.result.value?.status, 'completed')
  assert.equal(completed.length, 1)
})

test('404 / DoesNotExistError transitions async batch to expired and ignores stale poll responses after close', async () => {
  const clock = createFakeClock()
  const completed = []
  let resolveInFlight

  const controller = createBulkGiftCardBatchController({
    nextRequestKey: countingKeys(),
    schedule: clock.schedule,
    clearSchedule: clock.clearSchedule,
    onCompleted: (state) => completed.push(state),
    transport: {
      async submitBatch() {
        return { status: 'queued', mode: 'import', job_token: 'job-stale' }
      },
      fetchJob() {
        return new Promise((resolve, reject) => {
          resolveInFlight = { resolve, reject }
        })
      },
      async downloadCsv() {
        return null
      },
    },
  })

  controller.setMode('import')
  controller.applyCsvFile('cards.csv', BULK_CSV_SAMPLE)
  assert.equal(await controller.submit(), true)
  assert.equal(clock.pendingCount(), 1)

  // Start the poll tick, then close dialog while request is in flight.
  const tickPromise = clock.flushNext()
  controller.onClose()
  resolveInFlight.resolve({ status: 'failed', error: 'stale error should be ignored' })
  await tickPromise
  assert.equal(controller.jobFailedError.value, '')
  assert.equal(controller.activeJobToken.value, 'job-stale')

  // Reopening resumes polling immediately; a 404 expires the job cleanly.
  const resumeTick = controller.onOpen()
  resolveInFlight.reject({ status: 404, type: 'DoesNotExistError', message: 'Not found' })
  await resumeTick
  assert.equal(controller.jobExpired.value, true)
  assert.equal(controller.activeJobToken.value, null)
  assert.deepEqual(completed, [null])
})

test('validateBulkGenerateDraft, parseGiftCardCsvPreview, isExpiredBulkJobError, and bulkProgressPercent cover edge cases', () => {
  assert.ok(validateBulkGenerateDraft({ count: 0, initialValue: 100, codePrefix: '' }).count)
  assert.ok(validateBulkGenerateDraft({ count: 1001, initialValue: 100, codePrefix: '' }).count)
  assert.ok(validateBulkGenerateDraft({ count: 10, initialValue: 50, codePrefix: 'BAD$!' }).codePrefix)
  assert.deepEqual(validateBulkGenerateDraft({ count: '25', initialValue: '100', codePrefix: 'CORP-' }), {})

  const sample = [
    '\uFEFFGift Card Code,Remaining Balance,Currency,Note',
    'SHOP-1111-2222,120.50,INR,"Hello, world"',
    '',
    'SHOP-3333-4444,50,INR,Second card',
  ].join('\r\n')
  const preview = parseGiftCardCsvPreview(sample)
  assert.equal(preview.rowCount, 2)
  assert.deepEqual(preview.missingColumns, [])
  assert.deepEqual(validateCsvImportDraft({ csvContent: sample }), {})
  assert.ok(validateCsvImportDraft({ csvContent: 'email,amount\nfoo@example.com,50' }).csvContent)

  assert.equal(isExpiredBulkJobError({ status: 404 }), true)
  assert.equal(isExpiredBulkJobError({ exc_type: 'DoesNotExistError' }), true)
  assert.equal(isExpiredBulkJobError({ status: 401, message: 'Session expired' }), false)
  assert.equal(isExpiredBulkJobError({ status: 503, message: 'Service Unavailable' }), false)

  assert.equal(bulkProgressPercent({ total: 0, processed: 0 }), null)
  assert.equal(bulkProgressPercent({ total: 200, processed: 50 }), 25)
  assert.equal(bulkProgressPercent({ total: 200, processed: 250 }), 100)
})
