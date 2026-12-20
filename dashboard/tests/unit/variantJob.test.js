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
  assert.equal(formatVariantStage({ stage: 'queued', total: 0 }), 'Updating variants…')
  assert.equal(formatVariantStage({ stage: 'variants', done: 40, total: 120 }), 'Creating variants (40 of 120)…')
  assert.equal(formatVariantStage({ stage: 'pricing' }), 'Setting variant prices…')
  assert.equal(formatVariantStage({ stage: 'pages' }), 'Updating product pages…')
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
      connectedSyncDelayMs: 60000,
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
    percent: 23,
  })
  assert.equal(job.progress.value.done, 30)
  assert.equal(job.progress.value.percent, 23)

  // A slower initial HTTP response must not roll realtime progress backwards.
  resolveInitialStatus({ job_id: 'job-1', status: 'queued', stage: 'queued', done: 0, total: 60, percent: 0 })
  await Promise.resolve()
  assert.equal(job.progress.value.stage, 'variants')
  assert.equal(job.progress.value.done, 30)
  assert.equal(job.progress.value.percent, 23)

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

test('createVariantJobTracker keeps polling even when Socket.IO is connected so other viewers and dead workers never hang', async () => {
  const socket = createFakeSocket(true)
  const scope = effectScope()

  let staffCalls = 0
  const viewerJob = scope.run(() =>
    createVariantJobTracker({
      getSocket: () => socket,
      connectedSyncDelayMs: 10,
      fetchStatus: async () => {
        staffCalls += 1
        return staffCalls < 3
          ? { job_id: 'job-viewer', status: 'running', stage: 'variants', done: staffCalls * 20, total: 60, percent: staffCalls * 15 }
          : { job_id: 'job-viewer', status: 'done', stage: 'done', done: 60, total: 60, percent: 100, created: 60 }
      },
    }),
  )
  const viewerResult = await viewerJob.track({ job_id: 'job-viewer', item_template: 'Coat', total: 60 })
  assert.equal(viewerResult.created, 60)
  assert.equal(staffCalls, 3)

  let deadCalls = 0
  const deadWorkerJob = scope.run(() =>
    createVariantJobTracker({
      getSocket: () => socket,
      connectedSyncDelayMs: 10,
      fetchStatus: async () => {
        deadCalls += 1
        return deadCalls < 2
          ? { job_id: 'job-dead', status: 'running', stage: 'pricing', done: 60, total: 60, percent: 50 }
          : {
              job_id: 'job-dead',
              status: 'failed',
              stage: 'failed',
              can_retry: true,
              error: 'Variant creation stopped unexpectedly.',
            }
      },
    }),
  )
  await assert.rejects(
    deadWorkerJob.track({ job_id: 'job-dead', item_template: 'Coat', total: 60 }),
    /stopped unexpectedly/,
  )
  assert.equal(deadWorkerJob.progress.value.status, 'failed')
  assert.equal(deadWorkerJob.progress.value.can_retry, true)
  assert.equal(socket.listenerCount(VARIANT_REALTIME_EVENT), 0)
  scope.stop()
})

test('createVariantJobTracker catches fast finishes, supports setSnapshot, and falls back when disconnected', async () => {
  const socket = createFakeSocket(true)
  const scope = effectScope()

  const snapshotJob = scope.run(() =>
    createVariantJobTracker({
      getSocket: () => socket,
      fetchStatus: async () => {
        throw new Error('should not fetch for static failed snapshot')
      },
    }),
  )
  snapshotJob.setSnapshot({
    job_id: 'job-failed-prev',
    item_template: 'Shirt',
    status: 'failed',
    stage: 'failed',
    can_retry: true,
    error: 'Could not finish creating variants.',
  })
  assert.equal(snapshotJob.running.value, false)
  assert.equal(snapshotJob.progress.value.can_retry, true)

  const offlineSocket = createFakeSocket(false)
  let calls = 0
  const offlineJob = scope.run(() =>
    createVariantJobTracker({
      getSocket: () => offlineSocket,
      syncDelayMs: 10,
      fetchStatus: async () => {
        calls += 1
        return calls < 2
          ? { job_id: 'job-off', status: 'running', stage: 'variants', done: 20, total: 60, percent: 15 }
          : { job_id: 'job-off', status: 'done', stage: 'done', done: 60, total: 60, percent: 100, created: 60 }
      },
    }),
  )
  const offlineResult = await offlineJob.track({ job_id: 'job-off', item_template: 'Hat', total: 60 })
  assert.equal(offlineResult.created, 60)
  assert.equal(calls, 2)
  scope.stop()
})
