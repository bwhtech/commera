import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { useFetch } from '@vueuse/core'
import { parse } from '@vue/compiler-sfc'
import { computed, effectScope, nextTick, reactive, ref } from 'vue'
import {
  VARIANT_REALTIME_EVENT,
  bindProductVariantJobSync,
  createVariantJobCoordinator,
  formatVariantStage,
  serializeAsync,
} from '../../src/data/variantJobState.js'
import { loadApiModule } from '../helpers/loadApiModule.js'

function deferred() {
  let resolve
  let reject
  const promise = new Promise((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

async function flushMicrotasks(turns = 6) {
  for (let i = 0; i < turns; i += 1) await Promise.resolve()
  await nextTick()
}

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

function renderedText(value) {
  assert.equal(typeof value, 'function')
  const vnode = value()
  assert.equal(vnode.type, 'span')
  assert.equal(vnode.props?.innerHTML, undefined)
  return vnode.children
}

test('formatVariantStage describes each background stage cleanly', () => {
  assert.equal(formatVariantStage({ stage: 'queued', total: 1 }), 'Queued 1 variant…')
  assert.equal(formatVariantStage({ stage: 'queued', total: 120 }), 'Queued 120 variants…')
  assert.equal(formatVariantStage({ stage: 'queued', total: 0 }), 'Updating variants…')
  assert.equal(formatVariantStage({ stage: 'variants', done: 40, total: 120 }), 'Creating variants (40 of 120)…')
  assert.equal(formatVariantStage({ stage: 'pricing' }), 'Setting variant prices…')
  assert.equal(formatVariantStage({ stage: 'pages' }), 'Updating product pages…')
  assert.equal(formatVariantStage({ stage: 'done', created: 1 }), '1 variant created.')
  assert.equal(formatVariantStage({ stage: 'done', created: 12 }), '12 variants created.')
  assert.equal(formatVariantStage({ stage: 'done', created: 5, disabled: 2 }), 'Variants updated.')
  assert.equal(formatVariantStage({ stage: 'done', restored: 1 }), 'Variants updated.')
  assert.equal(formatVariantStage({ stage: 'done' }), 'Variants updated.')
  assert.equal(
    formatVariantStage({ stage: 'failed', can_retry: true }),
    'Could not finish updating variants. Completed changes were kept — retry to finish.',
  )
  assert.equal(
    formatVariantStage({ stage: 'failed', can_retry: false }),
    'Could not finish updating variants. Completed changes were kept. Open Edit options to try again.',
  )
  assert.equal(formatVariantStage({ stage: 'failed', error: 'Boom' }), 'Boom')
})

test('coordinator updates one async toast in place with finite auto-close duration and adds View product when away', async () => {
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
  const initialCall = toast.calls.at(-1)
  assert.equal(initialCall.type, 'loading')
  assert.equal(initialCall.options.id, 'job-1')
  assert.equal(initialCall.options.duration, 5000)
  assert.equal(initialCall.options.action.label, 'Hide')
  assert.equal(renderedText(initialCall.options.description), 'Cotton Tee · 0%')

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
  assert.equal(renderedText(toast.calls.at(-1).message), 'Creating variants (30 of 60)…')
  assert.equal(renderedText(toast.calls.at(-1).options.description), 'Cotton Tee · 23%')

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
  assert.equal(doneToast.options.duration, 5000)
  assert.equal(renderedText(doneToast.options.description), 'Cotton Tee')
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

test('coordinator renders product titles and errors as plain-text VNodes so HTML tags and entities stay literal', () => {
  const socket = createFakeSocket(true)
  const toast = createFakeToast()

  const coordinator = createVariantJobCoordinator({
    getSocket: () => socket,
    fetchStatus: async () => null,
    retryJob: async () => null,
    toast,
    connectedSyncDelayMs: 60000,
  })

  const rawTitle = 'Compare <b>sizes</b> &amp; fit'
  coordinator.start({ job_id: 'job-html', item_template: 'HtmlTee', total: 60 }, { title: rawTitle })
  assert.equal(renderedText(toast.calls.at(-1).options.description), `${rawTitle} · 0%`)

  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-html',
    status: 'failed',
    stage: 'failed',
    can_retry: false,
    error: 'Bad <em>tag</em> &amp; entity',
  })
  assert.equal(renderedText(toast.calls.at(-1).message), 'Bad <em>tag</em> &amp; entity')
  assert.equal(renderedText(toast.calls.at(-1).options.description), rawTitle)
  coordinator.dispose()
})

test('coordinator hides loading toast via Hide action without re-opening, then surfaces terminal status and Retry', async () => {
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

  // User clicks Hide on the loading toast: subsequent progress updates must not re-open it.
  toast.calls[0].options.action.onClick()
  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-fail',
    status: 'running',
    stage: 'variants',
    done: 20,
    total: 60,
    percent: 15,
  })
  assert.equal(toast.calls.length, 1)

  // Terminal failure uses a fresh settled toast id so it cannot collide with the exiting loading toast.
  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-fail',
    status: 'failed',
    stage: 'failed',
    can_retry: true,
    error: 'Could not finish creating variants.',
  })
  const errorToast = toast.calls.at(-1)
  assert.equal(errorToast.type, 'error')
  assert.equal(errorToast.options.id, 'job-fail:settled')
  assert.equal(errorToast.options.duration, Infinity)
  assert.equal(errorToast.options.action.label, 'Retry')

  await errorToast.options.action.onClick()
  assert.deepEqual(retriedIds, ['job-fail'])
  assert.equal(coordinator.jobs.Coat.job_id, 'job-retry')
  assert.ok(toast.calls.some((call) => call.type === 'dismiss' && call.id === 'job-fail:settled'))
  assert.equal(toast.calls.at(-1).type, 'loading')
  assert.equal(toast.calls.at(-1).options.id, 'job-retry')
  coordinator.dispose()
})

test('stale Retry action never submits a superseding job and starting or clearing a job dismisses old error toasts', async () => {
  const socket = createFakeSocket(true)
  const toast = createFakeToast()
  const retriedIds = []

  const coordinator = createVariantJobCoordinator({
    getSocket: () => socket,
    fetchStatus: async () => null,
    retryJob: async (jobId) => {
      retriedIds.push(jobId)
      return { queued: true, job_id: 'job-unexpected', item_template: 'Boots', total: 60 }
    },
    toast,
    connectedSyncDelayMs: 60000,
  })

  coordinator.start({ job_id: 'job-a', item_template: 'Boots', total: 60 }, { title: 'Rain Boots' })
  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-a',
    status: 'failed',
    stage: 'failed',
    can_retry: true,
    error: 'Worker stopped.',
  })
  const oldRetryClick = toast.calls.at(-1).options.action.onClick

  // Saving new options starts job B and dismisses job A's stale error toast.
  coordinator.start({ job_id: 'job-b', item_template: 'Boots', total: 60 }, { title: 'Rain Boots' })
  assert.ok(toast.calls.some((call) => call.type === 'dismiss' && call.id === 'job-a'))

  // Clicking the old Retry button from job A must not submit job B or dismiss job B's toast.
  const callsBeforeStaleClick = toast.calls.length
  const result = await oldRetryClick()
  assert.equal(result, null)
  assert.deepEqual(retriedIds, [])
  assert.equal(coordinator.jobs.Boots.job_id, 'job-b')
  assert.equal(toast.calls.length, callsBeforeStaleClick)

  // A synchronous edit that clears active_variant_job also dismisses a failed job's error toast.
  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-b',
    status: 'failed',
    stage: 'failed',
    can_retry: true,
    error: 'Worker stopped.',
  })
  coordinator.syncFromProduct('Boots', null, { snapshotSeq: coordinator.captureSnapshotSeq() })
  assert.equal(coordinator.jobs.Boots, undefined)
  assert.ok(toast.calls.some((call) => call.type === 'dismiss' && call.id === 'job-b'))
  coordinator.dispose()
})

test('stale get_product null snapshot started before failure keeps failed state and error toast intact', () => {
  const socket = createFakeSocket(true)
  const toast = createFakeToast()

  const coordinator = createVariantJobCoordinator({
    getSocket: () => socket,
    fetchStatus: async () => null,
    retryJob: async () => null,
    toast,
    connectedSyncDelayMs: 60000,
  })

  // Product read starts before job A is queued.
  const beforeQueueSeq = coordinator.captureSnapshotSeq()
  coordinator.start({ job_id: 'job-a', item_template: 'Jacket', total: 60 }, { title: 'Denim Jacket' })
  const midRunSeq = coordinator.captureSnapshotSeq()
  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-a',
    status: 'failed',
    stage: 'failed',
    can_retry: true,
    error: 'Worker stopped.',
  })
  const callsAfterFail = toast.calls.length

  // Both pre-queue and mid-run stale null snapshots must leave failed state and Retry toast intact.
  coordinator.syncFromProduct('Jacket', null, { title: 'Denim Jacket', snapshotSeq: beforeQueueSeq })
  coordinator.syncFromProduct('Jacket', null, { title: 'Denim Jacket', snapshotSeq: midRunSeq })
  assert.equal(coordinator.jobs.Jacket?.job_id, 'job-a')
  assert.equal(coordinator.jobs.Jacket?.status, 'failed')
  assert.equal(toast.calls.length, callsAfterFail)

  // A fresh read started after failure sees the superseded null state and clears both banner and toast.
  const freshSeq = coordinator.captureSnapshotSeq()
  coordinator.syncFromProduct('Jacket', null, { title: 'Denim Jacket', snapshotSeq: freshSeq })
  assert.equal(coordinator.jobs.Jacket, undefined)
  assert.ok(toast.calls.some((call) => call.type === 'dismiss' && call.id === 'job-a'))
  coordinator.dispose()
})

test('non-retryable error toast stays visible across post-failure reload and cleans up on manual close', () => {
  const socket = createFakeSocket(true)
  const toast = createFakeToast()

  const coordinator = createVariantJobCoordinator({
    getSocket: () => socket,
    fetchStatus: async () => null,
    retryJob: async () => null,
    toast,
    connectedSyncDelayMs: 60000,
  })

  coordinator.start({ job_id: 'job-val', item_template: 'Cap', total: 60 }, { title: 'Wool Cap' })
  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-val',
    status: 'failed',
    stage: 'failed',
    can_retry: false,
    error: 'Keep at least one variant on sale.',
  })
  const errorCall = toast.calls.at(-1)
  const callsAfterFail = toast.calls.length

  // Post-failure product reload returning the same non-retryable failure must not dismiss the toast.
  coordinator.syncFromProduct(
    'Cap',
    { job_id: 'job-val', status: 'failed', stage: 'failed', can_retry: false, error: 'Keep at least one variant on sale.' },
    { snapshotSeq: coordinator.captureSnapshotSeq() },
  )
  assert.equal(toast.calls.length, callsAfterFail)

  // Manually closing the error toast clears its tracked ID so later cleanup does not emit a redundant dismiss.
  errorCall.options.onDismiss()
  coordinator.syncFromProduct('Cap', null, { snapshotSeq: coordinator.captureSnapshotSeq() })
  assert.equal(toast.calls.length, callsAfterFail)

  // When a retryable failure loses can_retry on a fresh reload, its stale Retry toast is dismissed.
  coordinator.start({ job_id: 'job-stale-retry', item_template: 'Cap', total: 60 }, { title: 'Wool Cap' })
  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-stale-retry',
    status: 'failed',
    stage: 'failed',
    can_retry: true,
    error: 'Worker stopped.',
  })
  coordinator.syncFromProduct(
    'Cap',
    { job_id: 'job-stale-retry', status: 'failed', stage: 'failed', can_retry: false, error: 'Worker stopped.' },
    { snapshotSeq: coordinator.captureSnapshotSeq() },
  )
  assert.ok(toast.calls.some((call) => call.type === 'dismiss' && call.id === 'job-stale-retry'))
  coordinator.dispose()
})

test('bindProductVariantJobSync resists A->B->A superseded responses and queued-reload races through real useFetch and createQueuedReload', async () => {
  const { createQueuedReload } = await loadApiModule()
  const socket = createFakeSocket(true)
  const toast = createFakeToast()

  // Drive the real @vueuse/core useFetch state machine (executeCounter, AbortController, refetch, data/loading order).
  const calls = []
  const customFetch = (url, init) => {
    const responseGate = deferred()
    const bodyGate = deferred()
    const entry = {
      url,
      signal: init?.signal,
      deliverResponse(payload) {
        responseGate.resolve({
          ok: true,
          status: 200,
          statusText: 'OK',
          clone() {
            return { json: () => bodyGate.promise.then(() => ({ data: payload })) }
          },
        })
      },
      finishBody() {
        bodyGate.resolve()
      },
      resolve(payload) {
        this.deliverResponse(payload)
        this.finishBody()
      },
    }
    calls.push(entry)
    return responseGate.promise
  }

  const coordinator = createVariantJobCoordinator({
    getSocket: () => socket,
    fetchStatus: async () => ({ job_id: 'job-a', status: 'failed', stage: 'failed', can_retry: false, error: 'Superseded' }),
    retryJob: async () => null,
    toast,
    connectedSyncDelayMs: 60000,
  })

  const routeId = ref('ProdA')
  const url = computed(() => `/api/v2/method/commera.api.admin.catalog.get_product?item_template=${routeId.value}`)

  const scope = effectScope()
  let request
  let reloadProduct
  scope.run(() => {
    const fetched = useFetch(url, { refetch: true, fetch: customFetch }).get().json()
    request = reactive({
      data: computed(() => fetched.data.value?.data ?? null),
      loading: fetched.isFetching,
      aborted: fetched.aborted,
      reload: () => fetched.execute(),
    })
    bindProductVariantJobSync(request, coordinator)
    reloadProduct = createQueuedReload(request)
  })
  coordinator.onSettled((tpl) => {
    if (tpl === routeId.value) reloadProduct()
  })

  await flushMicrotasks()
  assert.equal(calls.length, 1)
  const req1 = calls[0]

  // Job A starts and fails while req1 (from before job A) is still in flight; onSettled queues req2 via createQueuedReload.
  coordinator.start({ job_id: 'job-a', item_template: 'ProdA', total: 60 }, { title: 'Product A' })
  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-a',
    status: 'failed',
    stage: 'failed',
    can_retry: true,
    error: 'Worker stopped.',
  })
  const callsAfterFail = toast.calls.length

  // req1 resolves with stale active_variant_job: null; it must keep its pre-failure stamp before req2 runs.
  req1.resolve({ name: 'ProdA', title: 'Product A', active_variant_job: null })
  await flushMicrotasks()
  assert.equal(coordinator.jobs.ProdA?.job_id, 'job-a')
  assert.equal(toast.calls.length, callsAfterFail)

  // createQueuedReload automatically dispatched req2 after req1 settled; deliver req2's HTTP response before A -> B -> A.
  assert.equal(calls.length, 2)
  const req2 = calls[1]
  req2.deliverResponse({ name: 'ProdA', title: 'Product A', active_variant_job: null })
  await flushMicrotasks()

  // Navigate A -> B -> A via real useFetch refetch:true while req2 is mid-body decode (already past fetch abort).
  routeId.value = 'ProdB'
  await flushMicrotasks()
  assert.equal(calls.length, 3)
  const reqB = calls[2]
  routeId.value = 'ProdA'
  await flushMicrotasks()
  assert.equal(calls.length, 4)
  const reqA2 = calls[3]

  // Finishing superseded req2's body after returning to ProdA must not clear job A or dismiss its error toast.
  req2.finishBody()
  reqB.resolve({ name: 'ProdB', title: 'Product B', active_variant_job: null })
  await flushMicrotasks()
  assert.equal(coordinator.jobs.ProdA?.job_id, 'job-a')
  assert.equal(toast.calls.length, callsAfterFail)

  // A pre-retry read (including reqA2 dispatched before retry) cannot overwrite post-retry state.
  const preRetrySeq = coordinator.captureSnapshotSeq()
  await coordinator.retry('ProdA', 'job-a')
  assert.equal(coordinator.jobs.ProdA?.can_retry, false)
  coordinator.syncFromProduct(
    'ProdA',
    { job_id: 'job-a', status: 'failed', stage: 'failed', can_retry: true, error: 'Worker stopped.' },
    { snapshotSeq: preRetrySeq },
  )
  reqA2.resolve({ name: 'ProdA', title: 'Product A', active_variant_job: null })
  await flushMicrotasks()
  assert.equal(coordinator.jobs.ProdA?.can_retry, false)

  // A fresh post-retry reload through createQueuedReload resolving null clears ProdA cleanly.
  reloadProduct()
  await flushMicrotasks()
  assert.equal(calls.length, 5)
  calls[4].resolve({ name: 'ProdA', title: 'Product A', active_variant_job: null })
  await flushMicrotasks()
  assert.equal(coordinator.jobs.ProdA, undefined)

  // Verify ProductDetail.vue wires the exact production path tested above.
  const detailSource = await readFile(new URL('../../src/pages/ProductDetail.vue', import.meta.url), 'utf8')
  const script = parse(detailSource).descriptor.scriptSetup?.content ?? ''
  assert.match(script, /productRequest\s*=\s*useAdminRead\('catalog\.get_product'[\s\S]*?refetch:\s*true/)
  assert.match(script, /bindProductRequestVariantJob\(productRequest\)/)
  assert.match(script, /reloadProduct\s*=\s*createQueuedReload\(productRequest\)/)

  scope.stop()
  coordinator.dispose()
})

test('delayed get_product responses never restart a completed or failed job or duplicate toasts', () => {
  const socket = createFakeSocket(true)
  const toast = createFakeToast()

  const coordinator = createVariantJobCoordinator({
    getSocket: () => socket,
    fetchStatus: async () => null,
    retryJob: async () => null,
    toast,
    connectedSyncDelayMs: 60000,
  })

  coordinator.start({ job_id: 'job-done', item_template: 'Tee', total: 60 }, { title: 'Cotton Tee' })
  socket.emit(VARIANT_REALTIME_EVENT, { job_id: 'job-done', status: 'done', stage: 'done', percent: 100 })
  const countAfterDone = toast.calls.length

  // Delayed get_product still reports job-done as running: must be ignored completely.
  coordinator.syncFromProduct('Tee', { job_id: 'job-done', status: 'running', stage: 'variants', total: 60 })
  assert.equal(coordinator.jobs.Tee, undefined)
  assert.equal(toast.calls.length, countAfterDone)

  // Same for a job that already failed: a delayed running snapshot must not flip it back to loading.
  coordinator.start({ job_id: 'job-err', item_template: 'Hat', total: 60 }, { title: 'Sun Hat' })
  socket.emit(VARIANT_REALTIME_EVENT, {
    job_id: 'job-err',
    status: 'failed',
    stage: 'failed',
    can_retry: true,
    error: 'Boom',
  })
  const countAfterFail = toast.calls.length
  coordinator.syncFromProduct('Hat', { job_id: 'job-err', status: 'running', stage: 'variants', total: 60 })
  assert.equal(coordinator.jobs.Hat.status, 'failed')
  assert.equal(toast.calls.length, countAfterFail)
  coordinator.dispose()
})

test('serializeAsync runs overlapping calls sequentially without cancelling earlier requests', async () => {
  const events = []
  let active = 0
  let maxConcurrent = 0

  const run = serializeAsync(async (label, fail = false) => {
    active += 1
    maxConcurrent = Math.max(maxConcurrent, active)
    events.push(`start:${label}`)
    await new Promise((resolve) => setTimeout(resolve, 10))
    events.push(`end:${label}`)
    active -= 1
    if (fail) throw new Error(label)
    return label
  })

  const first = run('job-1', true).catch((error) => `err:${error.message}`)
  const second = run('job-2')
  const [a, b] = await Promise.all([first, second])

  assert.equal(maxConcurrent, 1)
  assert.equal(a, 'err:job-1')
  assert.equal(b, 'job-2')
  assert.deepEqual(events, ['start:job-1', 'end:job-1', 'start:job-2', 'end:job-2'])
})

test('coordinator stops polling and dismisses spinner after repeated missing-job responses', async () => {
  const socket = createFakeSocket(true)
  const toast = createFakeToast()
  let polls = 0

  const coordinator = createVariantJobCoordinator({
    getSocket: () => socket,
    connectedSyncDelayMs: 5,
    fetchStatus: async () => {
      polls += 1
      return { missing: true }
    },
    retryJob: async () => null,
    toast,
  })

  const settled = new Promise((resolve) => {
    coordinator.onSettled((tpl, payload) => {
      if (tpl === 'Scarf') resolve(payload)
    })
  })

  coordinator.start({ job_id: 'job-expired', item_template: 'Scarf', total: 60 }, { title: 'Silk Scarf' })
  const outcome = await settled
  assert.equal(outcome.status, 'missing')
  assert.equal(polls, 3)
  assert.equal(coordinator.jobs.Scarf, undefined)
  assert.equal(socket.listenerCount(VARIANT_REALTIME_EVENT), 0)
  assert.ok(toast.calls.some((call) => call.type === 'dismiss' && call.id === 'job-expired'))
  coordinator.dispose()
})

test('coordinator keeps polling when connected so other viewers settle, and syncFromProduct stays quiet for prior failures', async () => {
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
      return null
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
