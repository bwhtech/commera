import { reactive } from 'vue'
import { __ } from './translation.js'

export const VARIANT_REALTIME_EVENT = 'commera_variant_progress'
const DISCONNECTED_SYNC_MS = 1500
const CONNECTED_SYNC_MS = 5000
const DONE_TOAST_MS = 5000
const STAGE_RANK = { queued: 0, variants: 1, pricing: 2, pages: 3, done: 4, failed: 4 }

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
  if (progress.stage === 'queued') return total > 0 ? __('Queued {0} variants…', [total]) : __('Updating variants…')
  if (progress.stage === 'variants') return __('Creating variants ({0} of {1})…', [done, total])
  if (progress.stage === 'pricing') return __('Setting variant prices…')
  if (progress.stage === 'pages') return __('Updating product pages…')
  if (progress.stage === 'done') return __('Finished creating variants.')
  if (progress.stage === 'failed') return progress.error || __('Could not create variants.')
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
  const dismissedLoadingToasts = new Set()
  const settledListeners = new Set()
  let activeSocket = null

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

  function showLoadingToast(progress) {
    if (!toast || dismissedLoadingToasts.has(progress.job_id)) return
    const title = titlesByTemplate.get(progress.item_template) || ''
    toast.loading(formatVariantStage(progress), {
      id: progress.job_id,
      description: formatProgressDescription(progress, title),
      duration: Infinity,
      onDismiss: () => {
        if (activeById.has(progress.job_id)) dismissedLoadingToasts.add(progress.job_id)
      },
    })
  }

  function showTerminalToast(progress) {
    if (!toast) return
    const itemTemplate = progress.item_template
    const title = titlesByTemplate.get(itemTemplate) || ''
    dismissedLoadingToasts.delete(progress.job_id)

    if (progress.status === 'done') {
      const action = isViewingProduct(itemTemplate)
        ? undefined
        : { label: __('View product'), onClick: () => openProduct(itemTemplate) }
      toast.success(formatVariantStage(progress), {
        id: progress.job_id,
        description: title || undefined,
        duration: DONE_TOAST_MS,
        action,
      })
      return
    }

    const action = progress.can_retry
      ? { label: __('Retry'), onClick: () => retry(itemTemplate) }
      : undefined
    toast.error(formatVariantStage(progress), {
      id: progress.job_id,
      description: title || undefined,
      duration: Infinity,
      action,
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
      if (jobs[itemTemplate]?.job_id === payload.job_id) delete jobs[itemTemplate]
      showTerminalToast(next)
      notifySettled(itemTemplate, next)
      return
    }

    jobs[itemTemplate] = next
    if (next.status === 'failed') {
      stopTracking(payload.job_id)
      showTerminalToast(next)
      notifySettled(itemTemplate, next)
      return
    }

    showLoadingToast(next)
  }

  function onRealtimeEvent(payload) {
    const entry = payload?.job_id ? activeById.get(payload.job_id) : null
    if (!entry) return
    applyUpdate(payload)
    if (activeById.has(entry.jobId)) scheduleSync(entry)
  }

  async function syncJob(jobId) {
    const entry = activeById.get(jobId)
    if (!entry) return
    try {
      const data = await fetchStatus(jobId)
      if (activeById.has(jobId) && data) applyUpdate(data)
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

    if (activeById.has(normalized.job_id)) {
      showLoadingToast(jobs[itemTemplate] ?? normalized)
      return
    }

    // Stop any previous job tracked on the same product before switching to the new one.
    const previous = jobs[itemTemplate]
    if (previous?.job_id && previous.job_id !== normalized.job_id) stopTracking(previous.job_id)

    jobs[itemTemplate] = normalized
    const entry = { jobId: normalized.job_id, itemTemplate, timer: null }
    activeById.set(normalized.job_id, entry)
    ensureSocketBound()
    showLoadingToast(normalized)
    syncJob(normalized.job_id)
  }

  function syncFromProduct(itemTemplate, serverJob, { title } = {}) {
    if (!itemTemplate) return
    if (title) titlesByTemplate.set(itemTemplate, title)

    if (!serverJob) {
      const existing = jobs[itemTemplate]
      if (existing && !activeById.has(existing.job_id)) delete jobs[itemTemplate]
      return
    }

    if (serverJob.status === 'failed') {
      const existing = jobs[itemTemplate]
      if (existing && activeById.has(existing.job_id)) return
      jobs[itemTemplate] = normalizeJob({ ...serverJob, item_template: itemTemplate })
      return
    }

    start({ ...serverJob, item_template: itemTemplate }, { title })
  }

  async function retry(itemTemplate) {
    const current = jobs[itemTemplate]
    if (!current?.job_id || retrying[itemTemplate]) return null
    const failedJobId = current.job_id
    retrying[itemTemplate] = true
    try {
      const queued = await retryJob(failedJobId)
      if (!queued?.queued) {
        // Refresh stale failed status so a superseded job hides its Retry button.
        const latest = await fetchStatus(failedJobId).catch(() => null)
        if (latest && jobs[itemTemplate]?.job_id === failedJobId) {
          jobs[itemTemplate] = normalizeJob({ ...latest, item_template: itemTemplate })
        }
        toast?.dismiss?.(failedJobId)
        return null
      }
      toast?.dismiss?.(failedJobId)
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
    dismissedLoadingToasts.clear()
  }

  return { jobs, retrying, start, syncFromProduct, retry, onSettled, dispose }
}
