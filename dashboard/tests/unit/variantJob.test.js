import assert from 'node:assert/strict'
import { test } from 'node:test'
import { VARIANT_REALTIME_EVENT, createVariantJobCoordinator, formatVariantStage } from '../../src/data/variantJobState.js'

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

function createFakeToast() {
  const calls = []
  return {
    calls,
    loading(message, options) {
      calls.push({ type: 'loading', message, options })
      return options?.id
    },
    success(message, options) {
      calls.push({ type: 'success', message, options })
      return options?.id
    },
    error(message, options) {
      calls.push({ type: 'error', message, options })
      return options?.id
    },
    dismiss(id) {
      calls.push({ type: 'dismiss', id })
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

test('coordinator updates one async toast in place across Socket.IO stages and adds View product when away', async () => {
  const socket = createFakeSocket(true)
  const toast = createFakeToast()
  const opened = []
  const settled = []
  let viewing = false

  let resolveInitialStatus
  const initialStatus = new Promise((resolve) => {
    resolveInitialStatus = resolve
  })

  const coordinator = createVariantJobCoordinator({
    getSocket: () => socket,
    fetchStatus: () => initialStatus,
    retryJob: async () => null,
    toast,
    isViewingProduct: () => viewing,
    openProduct: (id) => opened.push(id),
    connectedSyncDelayMs: 60000,
  })
  coordinator.onSettled((itemTemplate, payload) => settled.push({ itemTemplate, status: payload.status }))

  coordinator.start({ job_id: 'job-1', item_template: 'Tee', total: 60 }, { title: 'Cotton Tee' })
  assert.equal(socket.listenerCount(VARIANT_REALTIME_EVENT), 1)
  assert.equal(toast.calls.at(-1).type, 'loading')
  assert.equal(toast.calls.at(-1).options.id, 'job-1')
  assert.equal(toast.calls.at(-1).options.description, 'Cotton Tee · 0%')

  // Foreign job events are ignored.
  socket.emit(VARIANT_REALTIME_EVENT, { job_id: 'other-job', status: 'done', percent: 100 })
  assert.equal(coordinator.jobs.Tee.percent, 0)

  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-1',
    status: 'running',
    stage: 'variants',
    done: 30,
    total: 60,
    percent: 23,
  })
  assert.equal(coordinator.jobs.Tee.done, 30)
  assert.equal(toast.calls.at(-1).type, 'loading')
  assert.equal(toast.calls.at(-1).message, 'Creating variants (30 of 60)…')
  assert.equal(toast.calls.at(-1).options.description, 'Cotton Tee · 23%')

  // A slower initial HTTP response must not roll realtime progress backwards.
  resolveInitialStatus({ job_id: 'job-1', status: 'queued', stage: 'queued', done: 0, total: 60, percent: 0 })
  await Promise.resolve()
  assert.equal(coordinator.jobs.Tee.stage, 'variants')
  assert.equal(coordinator.jobs.Tee.percent, 23)

  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-1',
    status: 'done',
    stage: 'done',
    done: 60,
    total: 60,
    percent: 100,
    created: 60,
  })

  assert.equal(coordinator.jobs.Tee, undefined)
  assert.equal(socket.listenerCount(VARIANT_REALTIME_EVENT), 0)
  assert.deepEqual(settled, [{ itemTemplate: 'Tee', status: 'done' }])
  const doneToast = toast.calls.at(-1)
  assert.equal(doneToast.type, 'success')
  assert.equal(doneToast.options.id, 'job-1')
  assert.equal(doneToast.options.description, 'Cotton Tee')
  assert.equal(doneToast.options.action.label, 'View product')
  doneToast.options.action.onClick()
  assert.deepEqual(opened, ['Tee'])

  // When already viewing the product, omit the redundant View product action.
  viewing = true
  coordinator.start({ job_id: 'job-2', item_template: 'Tee', total: 60 }, { title: 'Cotton Tee' })
  socket.emit(VARIANT_REALTIME_EVENT, { job_id: 'job-2', status: 'done', stage: 'done', percent: 100 })
  assert.equal(toast.calls.at(-1).options.action, undefined)
  coordinator.dispose()
})

test('coordinator respects manual loading-toast dismissal while still surfacing terminal status and Retry', async () => {
  const socket = createFakeSocket(true)
  const toast = createFakeToast()
  const retriedIds = []

  const coordinator = createVariantJobCoordinator({
    getSocket: () => socket,
    fetchStatus: async () => null,
    retryJob: async (jobId) => {
      retriedIds.push(jobId)
      return { queued: true, job_id: 'job-retry', item_template: 'Coat', total: 40 }
    },
    toast,
    connectedSyncDelayMs: 60000,
  })

  coordinator.start({ job_id: 'job-fail', item_template: 'Coat', total: 60 }, { title: 'Wool Coat' })
  assert.equal(toast.calls.length, 1)

  // User manually closes the loading toast: subsequent progress updates must not re-open it.
  toast.calls[0].options.onDismiss()
  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-fail',
    status: 'running',
    stage: 'variants',
    done: 20,
    total: 60,
    percent: 15,
  })
  assert.equal(toast.calls.length, 1)

  // Terminal failure still surfaces an error toast with a working Retry action.
  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-fail',
    status: 'failed',
    stage: 'failed',
    can_retry: true,
    error: 'Could not finish creating variants.',
  })
  const errorToast = toast.calls.at(-1)
  assert.equal(errorToast.type, 'error')
  assert.equal(errorToast.options.id, 'job-fail')
  assert.equal(errorToast.options.action.label, 'Retry')

  await errorToast.options.action.onClick()
  assert.deepEqual(retriedIds, ['job-fail'])
  assert.equal(coordinator.jobs.Coat.job_id, 'job-retry')
  assert.ok(toast.calls.some((call) => call.type === 'dismiss' && call.id === 'job-fail'))
  assert.equal(toast.calls.at(-1).type, 'loading')
  assert.equal(toast.calls.at(-1).options.id, 'job-retry')
  coordinator.dispose()
})

test('coordinator keeps polling when connected so other viewers and dead workers settle, and syncFromProduct stays quiet for prior failures', async () => {
  const socket = createFakeSocket(true)
  const toast = createFakeToast()

  let staffCalls = 0
  const coordinator = createVariantJobCoordinator({
    getSocket: () => socket,
    connectedSyncDelayMs: 10,
    fetchStatus: async (jobId) => {
      if (jobId === 'job-viewer') {
        staffCalls += 1
        return staffCalls < 3
          ? { job_id: 'job-viewer', status: 'running', stage: 'variants', done: staffCalls * 20, total: 60, percent: staffCalls * 15 }
          : { job_id: 'job-viewer', status: 'done', stage: 'done', done: 60, total: 60, percent: 100, created: 60 }
      }
      return {
        job_id: 'job-dead',
        status: 'failed',
        stage: 'failed',
        can_retry: true,
        error: 'Variant creation stopped unexpectedly.',
      }
    },
    retryJob: async () => null,
    toast,
  })

  // Loading a product with a previously failed job shows the inline state without popping an unrequested toast.
  coordinator.syncFromProduct('Shirt', {
    job_id: 'job-old-fail',
    status: 'failed',
    stage: 'failed',
    can_retry: true,
    error: 'Previous error',
  })
  assert.equal(coordinator.jobs.Shirt.can_retry, true)
  assert.equal(toast.calls.length, 0)

  // Another staff user viewing a running job settles via the connected safety poll.
  const settled = new Promise((resolve) => {
    coordinator.onSettled((tpl, payload) => {
      if (tpl === 'Parka') resolve(payload)
    })
  })
  coordinator.syncFromProduct('Parka', { job_id: 'job-viewer', status: 'running', stage: 'variants', total: 60 })
  const result = await settled
  assert.equal(result.created, 60)
  assert.equal(staffCalls, 3)
  assert.equal(toast.calls.at(-1).type, 'success')
  coordinator.dispose()
})
