import assert from 'node:assert/strict'
import { test } from 'node:test'
import { effectScope } from 'vue'
import { VARIANT_REALTIME_EVENT, createVariantJobTracker, formatVariantStage } from '../../src/data/variantJobState.js'

function createFakeSocket(connected = true) {
  const listeners = new Map()
  return {
    connected,
    on(event, handler) {
      if (!listeners.has(event)) listeners.set(event, new Set())
      listeners.get(event).add(handler)
    },
    off(event, handler) {
      listeners.get(event)?.delete(handler)
    },
    emit(event, payload) {
      for (const handler of [...(listeners.get(event) ?? [])]) handler(payload)
    },
    listenerCount(event) {
      return listeners.get(event)?.size ?? 0
    },
  }
}

test('formatVariantStage describes each background stage cleanly', () => {
  assert.equal(formatVariantStage({ stage: 'queued', total: 120 }), 'Queued 120 variants…')
  assert.equal(formatVariantStage({ stage: 'variants', done: 40, total: 120 }), 'Creating variants (40 of 120)…')
  assert.equal(formatVariantStage({ stage: 'pages' }), 'Updating product pages…')
  assert.equal(formatVariantStage({ stage: 'pricing' }), 'Setting variant prices…')
  assert.equal(formatVariantStage({ stage: 'done' }), 'Finished creating variants.')
  assert.equal(formatVariantStage({ stage: 'failed', error: 'Boom' }), 'Boom')
})

test('createVariantJobTracker tracks realtime Socket.IO progress and ignores stale or foreign events', async () => {
  const socket = createFakeSocket(true)
  let resolveInitialStatus
  const initialStatus = new Promise((resolve) => {
    resolveInitialStatus = resolve
  })

  const scope = effectScope()
  const job = scope.run(() =>
    createVariantJobTracker({
      getSocket: () => socket,
      fetchStatus: () => initialStatus,
    }),
  )

  const pending = job.track({ job_id: 'job-1', item_template: 'Tee', total: 60 })
  assert.equal(job.running.value, true)
  assert.equal(socket.listenerCount(VARIANT_REALTIME_EVENT), 1)

  socket.emit(VARIANT_REALTIME_EVENT, { job_id: 'other-job', status: 'done', percent: 100 })
  assert.equal(job.progress.value.percent, 0)

  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-1',
    status: 'running',
    stage: 'variants',
    done: 30,
    total: 60,
    percent: 40,
  })
  assert.equal(job.progress.value.done, 30)
  assert.equal(job.progress.value.percent, 40)

  // A slower initial HTTP response must not roll realtime progress backwards.
  resolveInitialStatus({ job_id: 'job-1', status: 'queued', stage: 'queued', done: 0, total: 60, percent: 0 })
  await Promise.resolve()
  assert.equal(job.progress.value.stage, 'variants')
  assert.equal(job.progress.value.done, 30)
  assert.equal(job.progress.value.percent, 40)

  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-1',
    status: 'done',
    stage: 'done',
    done: 60,
    total: 60,
    percent: 100,
    created: 60,
    disabled: 0,
    restored: 0,
  })

  const result = await pending
  assert.equal(result.created, 60)
  assert.equal(job.running.value, false)
  assert.equal(socket.listenerCount(VARIANT_REALTIME_EVENT), 0)
  scope.stop()
})

test('createVariantJobTracker catches fast finishes, rejects failures, and falls back when disconnected', async () => {
  const socket = createFakeSocket(true)
  const scope = effectScope()
  const doneJob = scope.run(() =>
    createVariantJobTracker({
      getSocket: () => socket,
      fetchStatus: async () => ({
        job_id: 'job-fast',
        status: 'done',
        stage: 'done',
        done: 80,
        total: 80,
        percent: 100,
        created: 80,
      }),
    }),
  )
  const fastResult = await doneJob.track({ job_id: 'job-fast', item_template: 'Shirt', total: 80 })
  assert.equal(fastResult.created, 80)

  const failedJob = scope.run(() =>
    createVariantJobTracker({
      getSocket: () => socket,
      fetchStatus: async () => ({ job_id: 'job-fail', status: 'running', stage: 'variants', done: 10, total: 80, percent: 10 }),
    }),
  )
  const pendingFail = failedJob.track({ job_id: 'job-fail', item_template: 'Shirt', total: 80 })
  socket.emit(VARIANT_REALTIME_EVENT, { job_id: 'job-fail', status: 'failed', stage: 'failed', error: 'Worker stopped' })
  await assert.rejects(pendingFail, /Worker stopped/)
  assert.equal(socket.listenerCount(VARIANT_REALTIME_EVENT), 0)

  const offlineSocket = createFakeSocket(false)
  let calls = 0
  const offlineJob = scope.run(() =>
    createVariantJobTracker({
      getSocket: () => offlineSocket,
      syncDelayMs: 10,
      fetchStatus: async () => {
        calls += 1
        return calls < 2
          ? { job_id: 'job-off', status: 'running', stage: 'variants', done: 20, total: 60, percent: 26 }
          : { job_id: 'job-off', status: 'done', stage: 'done', done: 60, total: 60, percent: 100, created: 60 }
      },
    }),
  )
  const offlineResult = await offlineJob.track({ job_id: 'job-off', item_template: 'Hat', total: 60 })
  assert.equal(offlineResult.created, 60)
  assert.equal(calls, 2)
  scope.stop()
})
