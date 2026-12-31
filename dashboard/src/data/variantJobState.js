import { h, reactive, watch } from 'vue'
import { __ } from './translation.js'

export const VARIANT_REALTIME_EVENT = 'commera_variant_progress'
const DISCONNECTED_SYNC_MS = 1500
const CONNECTED_SYNC_MS = 5000
const DONE_TOAST_MS = 5000
const MAX_MISSING_POLLS = 3
const MAX_SETTLED_JOBS = 200
const STAGE_RANK = { queued: 0, variants: 1, pricing: 2, pages: 3, done: 4, failed: 4 }

// Serialize shared useCall requests so concurrent jobs never abort each other.
export function serializeAsync(fn) {
  let tail = Promise.resolve()
  return (...args) => {
    const run = tail.then(() => fn(...args))
    tail = run.catch(() => null)
    return run
  }
}

// Render toast text as a plain Vue VNode so frappe-ui never parses titles or errors as HTML.
function plainText(text) {
  return () => h('span', text)
}

function isStaleUpdate(current, incoming) {
  if (!current || incoming.status === 'done' || incoming.status === 'failed') return false
  const currentRank = STAGE_RANK[current.stage] ?? 0
  const incomingRank = STAGE_RANK[incoming.stage] ?? 0
  if (incomingRank !== currentRank) return incomingRank < currentRank
  return (incoming.done ?? 0) < (current.done ?? 0) || (incoming.percent ?? 0) < (current.percent ?? 0)
}

export function formatVariantStage(progress) {
  if (!progress) return ''
  const done = progress.done ?? 0
  const total = progress.total ?? 0
  if (progress.stage === 'queued') {
    if (total === 1) return __('Queued 1 variant…')
    return total > 0 ? __('Queued {0} variants…', [total]) : __('Updating variants…')
  }
  if (progress.stage === 'variants') return __('Creating variants ({0} of {1})…', [done, total])
  if (progress.stage === 'pricing') return __('Setting variant prices…')
  if (progress.stage === 'pages') return __('Updating product pages…')
  if (progress.stage === 'done') {
    const created = progress.created ?? 0
    const disabled = progress.disabled ?? 0
    const restored = progress.restored ?? 0
    if (disabled || restored || !created) return __('Variants updated.')
    return created === 1 ? __('1 variant created.') : __('{0} variants created.', [created])
  }
  if (progress.stage === 'failed' || progress.status === 'failed') {
    if (progress.error) return progress.error
    return progress.can_retry
      ? __('Could not finish updating variants. Completed changes were kept — retry to finish.')
      : __('Could not finish updating variants. Completed changes were kept. Open Edit options to try again.')
  }
  return __('Creating variants…')
}

function formatProgressDescription(progress, title) {
  const percent = `${Math.max(0, Math.min(100, Math.round(progress.percent ?? 0)))}%`
  return title ? `${title} · ${percent}` : percent
}

function normalizeJob(jobMeta) {
  return {
    job_id: jobMeta.job_id,
    item_template: jobMeta.item_template ?? jobMeta.name,
    status: jobMeta.status ?? 'queued',
    stage: jobMeta.stage ?? 'queued',
    done: jobMeta.done ?? 0,
    total: jobMeta.total ?? 0,
    percent: jobMeta.percent ?? 0,
    created: jobMeta.created ?? 0,
    disabled: jobMeta.disabled ?? 0,
    restored: jobMeta.restored ?? 0,
    can_retry: Boolean(jobMeta.can_retry),
    error: jobMeta.error ?? null,
  }
}

export function createVariantJobCoordinator({
  getSocket,
  fetchStatus,
  retryJob,
  toast,
  isViewingProduct = () => false,
  openProduct = () => {},
  syncDelayMs = DISCONNECTED_SYNC_MS,
  connectedSyncDelayMs = CONNECTED_SYNC_MS,
}) {
  const jobs = reactive({})
  const retrying = reactive({})

  const activeById = new Map()
  const titlesByTemplate = new Map()
  const hiddenLoadingToasts = new Set()
  const toastIdByJob = new Map()
  const settledJobs = new Map()
  const jobSeqByTemplate = new Map()
  const settledListeners = new Set()
  let activeSocket = null
  let changeSeq = 0

  function touchTemplate(itemTemplate) {
    changeSeq += 1
    if (itemTemplate) jobSeqByTemplate.set(itemTemplate, changeSeq)
    return changeSeq
  }

  function captureSnapshotSeq() {
    return changeSeq
  }

  function recordSettled(jobId, status) {
    settledJobs.delete(jobId)
    settledJobs.set(jobId, status)
    if (settledJobs.size > MAX_SETTLED_JOBS) {
      settledJobs.delete(settledJobs.keys().next().value)
    }
  }

  function ensureSocketBound() {
    if (activeSocket) return
    activeSocket = getSocket?.() ?? null
    activeSocket?.on(VARIANT_REALTIME_EVENT, onRealtimeEvent)
    activeSocket?.on('connect', onSocketConnect)
  }

  function releaseSocketIfIdle() {
    if (activeById.size > 0 || !activeSocket) return
    activeSocket.off(VARIANT_REALTIME_EVENT, onRealtimeEvent)
    activeSocket.off('connect', onSocketConnect)
    activeSocket = null
  }

  function clearJobTimer(entry) {
    if (!entry.timer) return
    clearTimeout(entry.timer)
    entry.timer = null
  }

  function stopTracking(jobId) {
    const entry = activeById.get(jobId)
    if (!entry) return
    clearJobTimer(entry)
    activeById.delete(jobId)
    releaseSocketIfIdle()
  }

  function notifySettled(itemTemplate, payload) {
    for (const listener of [...settledListeners]) listener(itemTemplate, payload)
  }

  function dismissJobToast(jobId) {
    if (!jobId) return
    hiddenLoadingToasts.delete(jobId)
    const toastId = toastIdByJob.get(jobId)
    if (!toastId) return
    toastIdByJob.delete(jobId)
    toast?.dismiss?.(toastId)
  }

  function hideLoadingToast(jobId) {
    if (!activeById.has(jobId)) return
    hiddenLoadingToasts.add(jobId)
    toastIdByJob.delete(jobId)
  }

  function showLoadingToast(progress) {
    if (!toast || hiddenLoadingToasts.has(progress.job_id)) return
    const title = titlesByTemplate.get(progress.item_template) || ''
    toastIdByJob.set(progress.job_id, progress.job_id)
    toast.loading(plainText(formatVariantStage(progress)), {
      id: progress.job_id,
      description: plainText(formatProgressDescription(progress, title)),
      // vue-sonner skips timers while type === 'loading' and reuses this duration on success morph.
      duration: DONE_TOAST_MS,
      action: {
        label: __('Hide'),
        onClick: () => hideLoadingToast(progress.job_id),
      },
    })
  }

  function showTerminalToast(progress) {
    if (!toast) return
    const itemTemplate = progress.item_template
    const title = titlesByTemplate.get(itemTemplate) || ''
    const wasHidden = hiddenLoadingToasts.delete(progress.job_id)
    const toastId = wasHidden ? `${progress.job_id}:settled` : progress.job_id
    const description = title ? plainText(title) : undefined

    if (progress.status === 'done') {
      toastIdByJob.delete(progress.job_id)
      const action = isViewingProduct(itemTemplate)
        ? undefined
        : { label: __('View product'), onClick: () => openProduct(itemTemplate) }
      toast.success(plainText(formatVariantStage(progress)), {
        id: toastId,
        description,
        duration: DONE_TOAST_MS,
        action,
      })
      return
    }

    toastIdByJob.set(progress.job_id, toastId)
    const failedJobId = progress.job_id
    const action = progress.can_retry
      ? { label: __('Retry'), onClick: () => retry(itemTemplate, failedJobId) }
      : undefined
    toast.error(plainText(formatVariantStage(progress)), {
      id: toastId,
      description,
      duration: Infinity,
      action,
      onDismiss: () => {
        if (toastIdByJob.get(failedJobId) === toastId) toastIdByJob.delete(failedJobId)
      },
    })
  }

  function scheduleSync(entry) {
    clearJobTimer(entry)
    if (!activeById.has(entry.jobId)) return
    const delay = activeSocket?.connected ? connectedSyncDelayMs : syncDelayMs
    entry.timer = setTimeout(() => syncJob(entry.jobId), delay)
  }

  function applyUpdate(payload) {
    if (!payload?.job_id) return
    const entry = activeById.get(payload.job_id)
    if (!entry) return

    const itemTemplate = entry.itemTemplate
    const current = jobs[itemTemplate]
    if (current?.job_id === payload.job_id && isStaleUpdate(current, payload)) return

    const next = normalizeJob({ ...current, ...payload, item_template: itemTemplate })
    if (next.status === 'done') {
      stopTracking(payload.job_id)
      recordSettled(payload.job_id, 'done')
      touchTemplate(itemTemplate)
      if (jobs[itemTemplate]?.job_id === payload.job_id) delete jobs[itemTemplate]
      showTerminalToast(next)
      notifySettled(itemTemplate, next)
      return
    }

    jobs[itemTemplate] = next
    if (next.status === 'failed') {
      stopTracking(payload.job_id)
      recordSettled(payload.job_id, 'failed')
      touchTemplate(itemTemplate)
      showTerminalToast(next)
      notifySettled(itemTemplate, next)
      return
    }

    showLoadingToast(next)
  }

  function onRealtimeEvent(payload) {
    const entry = payload?.job_id ? activeById.get(payload.job_id) : null
    if (!entry) return
    entry.missingCount = 0
    applyUpdate(payload)
    if (activeById.has(entry.jobId)) scheduleSync(entry)
  }

  async function syncJob(jobId) {
    const entry = activeById.get(jobId)
    if (!entry) return
    try {
      const data = await fetchStatus(jobId)
      if (!activeById.has(jobId)) return
      if (data?.missing) {
        entry.missingCount += 1
        if (entry.missingCount >= MAX_MISSING_POLLS) {
          const current = jobs[entry.itemTemplate]
          stopTracking(jobId)
          recordSettled(jobId, 'missing')
          touchTemplate(entry.itemTemplate)
          dismissJobToast(jobId)
          if (jobs[entry.itemTemplate]?.job_id === jobId) delete jobs[entry.itemTemplate]
          notifySettled(entry.itemTemplate, { ...current, job_id: jobId, status: 'missing' })
          return
        }
      } else if (data) {
        entry.missingCount = 0
        applyUpdate(data)
      }
    } catch {
      // Transient fetch errors are retried on the next realtime event or safety poll.
    }
    const stillActive = activeById.get(jobId)
    if (stillActive) scheduleSync(stillActive)
  }

  function onSocketConnect() {
    for (const entry of [...activeById.values()]) {
      clearJobTimer(entry)
      syncJob(entry.jobId)
    }
  }

  function start(jobMeta, { title } = {}) {
    const normalized = normalizeJob(jobMeta)
    const itemTemplate = normalized.item_template
    if (!itemTemplate || !normalized.job_id) return
    if (title) titlesByTemplate.set(itemTemplate, title)
    if (settledJobs.has(normalized.job_id) || normalized.status === 'done' || normalized.status === 'failed') return

    if (activeById.has(normalized.job_id)) {
      showLoadingToast(jobs[itemTemplate] ?? normalized)
      return
    }

    // Stop any previous job tracked on the same product and clear its toast before switching.
    const previous = jobs[itemTemplate]
    if (previous?.job_id && previous.job_id !== normalized.job_id) {
      stopTracking(previous.job_id)
      dismissJobToast(previous.job_id)
    }

    jobs[itemTemplate] = normalized
    touchTemplate(itemTemplate)
    const entry = { jobId: normalized.job_id, itemTemplate, timer: null, missingCount: 0 }
    activeById.set(normalized.job_id, entry)
    ensureSocketBound()
    showLoadingToast(normalized)
    syncJob(normalized.job_id)
  }

  function syncFromProduct(itemTemplate, serverJob, { title, snapshotSeq } = {}) {
    if (!itemTemplate) return
    if (title) titlesByTemplate.set(itemTemplate, title)

    // Ignore product snapshots started before a newer local job transition for this product.
    const latestSeq = jobSeqByTemplate.get(itemTemplate) ?? 0
    if (snapshotSeq != null && snapshotSeq < latestSeq) return

    if (!serverJob) {
      const existing = jobs[itemTemplate]
      if (existing && !activeById.has(existing.job_id)) {
        dismissJobToast(existing.job_id)
        delete jobs[itemTemplate]
      }
      return
    }

    const priorOutcome = settledJobs.get(serverJob.job_id)
    if (priorOutcome === 'done' || priorOutcome === 'missing') return
    if (serverJob.status === 'done') {
      recordSettled(serverJob.job_id, 'done')
      return
    }

    if (serverJob.status === 'failed') {
      const existing = jobs[itemTemplate]
      if (existing && activeById.has(existing.job_id)) return
      if (existing?.job_id && existing.job_id !== serverJob.job_id) dismissJobToast(existing.job_id)
      if (existing?.job_id === serverJob.job_id && existing.can_retry && !serverJob.can_retry) {
        dismissJobToast(serverJob.job_id)
      }
      jobs[itemTemplate] = normalizeJob({ ...serverJob, item_template: itemTemplate })
      return
    }

    start({ ...serverJob, item_template: itemTemplate }, { title })
  }

  async function retry(itemTemplate, expectedJobId = null) {
    const current = jobs[itemTemplate]
    if (expectedJobId && current?.job_id !== expectedJobId) {
      dismissJobToast(expectedJobId)
      return null
    }
    if (!current?.job_id || current.status !== 'failed' || !current.can_retry || retrying[itemTemplate]) return null

    const failedJobId = current.job_id
    retrying[itemTemplate] = true
    try {
      const queued = await retryJob(failedJobId)
      if (!queued?.queued) {
        // Refresh stale failed status so a superseded job hides its Retry button.
        const latest = await fetchStatus(failedJobId).catch(() => null)
        if (latest?.missing && jobs[itemTemplate]?.job_id === failedJobId) {
          delete jobs[itemTemplate]
          touchTemplate(itemTemplate)
        } else if (latest && jobs[itemTemplate]?.job_id === failedJobId) {
          jobs[itemTemplate] = normalizeJob({ ...latest, item_template: itemTemplate })
          touchTemplate(itemTemplate)
        }
        dismissJobToast(failedJobId)
        return null
      }
      dismissJobToast(failedJobId)
      start(queued, { title: titlesByTemplate.get(itemTemplate) })
      return queued
    } finally {
      retrying[itemTemplate] = false
    }
  }

  function onSettled(listener) {
    settledListeners.add(listener)
    return () => settledListeners.delete(listener)
  }

  function dispose() {
    for (const jobId of [...activeById.keys()]) stopTracking(jobId)
    settledListeners.clear()
    hiddenLoadingToasts.clear()
    toastIdByJob.clear()
    settledJobs.clear()
    jobSeqByTemplate.clear()
  }

  return { jobs, retrying, captureSnapshotSeq, start, syncFromProduct, retry, onSettled, dispose }
}

// Stamp each product read at dispatch and sync only from the current request's committed data.
export function bindProductVariantJobSync(request, coordinator) {
  let snapshotSeq = coordinator.captureSnapshotSeq()
  const stopDispatch = watch(
    () => [request.loading, request.aborted],
    ([loading, aborted]) => {
      if (loading && !aborted) snapshotSeq = coordinator.captureSnapshotSeq()
    },
    { flush: 'sync' },
  )
  const stopData = watch(
    () => request.data,
    (data) => {
      if (!data?.name) return
      coordinator.syncFromProduct(data.name, data.active_variant_job ?? null, {
        title: data.title,
        snapshotSeq,
      })
    },
    { immediate: true, flush: 'sync' },
  )
  return () => {
    stopDispatch()
    stopData()
  }
}
