import { computed, onScopeDispose, ref } from 'vue'
import { __ } from './translation.js'

export const VARIANT_REALTIME_EVENT = 'commera_variant_progress'
const DISCONNECTED_SYNC_MS = 1500
const CONNECTED_SYNC_MS = 5000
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

export function createVariantJobTracker({
  getSocket,
  fetchStatus,
  syncDelayMs = DISCONNECTED_SYNC_MS,
  connectedSyncDelayMs = CONNECTED_SYNC_MS,
}) {
  const progress = ref(null)
  const running = computed(() => progress.value?.status === 'queued' || progress.value?.status === 'running')

  let activeJobId = null
  let activeSocket = null
  let syncTimer = null
  let resolveRun = null
  let rejectRun = null

  function clearSyncTimer() {
    if (!syncTimer) return
    clearTimeout(syncTimer)
    syncTimer = null
  }

  function detach() {
    clearSyncTimer()
    if (activeSocket) {
      activeSocket.off(VARIANT_REALTIME_EVENT, onRealtimeEvent)
      activeSocket.off('connect', onSocketConnect)
      activeSocket = null
    }
    activeJobId = null
  }

  function applyUpdate(payload) {
    if (!payload || payload.job_id !== activeJobId) return
    if (isStaleUpdate(progress.value, payload)) return
    progress.value = { ...progress.value, ...payload }
    if (payload.status === 'done') {
      const done = resolveRun
      resolveRun = null
      rejectRun = null
      detach()
      done?.(payload)
    } else if (payload.status === 'failed') {
      const fail = rejectRun
      resolveRun = null
      rejectRun = null
      detach()
      fail?.(new Error(payload.error || __('Could not create variants.')))
    }
  }

  function scheduleSync() {
    clearSyncTimer()
    if (!activeJobId) return
    const delay = activeSocket?.connected ? connectedSyncDelayMs : syncDelayMs
    syncTimer = setTimeout(syncStatus, delay)
  }

  function onRealtimeEvent(payload) {
    applyUpdate(payload)
    if (activeJobId) scheduleSync()
  }

  async function syncStatus() {
    const jobId = activeJobId
    if (!jobId) return
    try {
      const data = await fetchStatus(jobId)
      if (jobId === activeJobId && data) applyUpdate(data)
    } catch {
      // Transient fetch errors are retried on the next realtime event or safety poll.
    }
    scheduleSync()
  }

  function onSocketConnect() {
    clearSyncTimer()
    syncStatus()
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

  function setSnapshot(jobMeta) {
    detach()
    resolveRun = null
    rejectRun = null
    progress.value = jobMeta ? normalizeJob(jobMeta) : null
  }

  function track(jobMeta) {
    detach()
    activeJobId = jobMeta.job_id
    progress.value = normalizeJob(jobMeta)

    activeSocket = getSocket?.() ?? null
    activeSocket?.on(VARIANT_REALTIME_EVENT, onRealtimeEvent)
    activeSocket?.on('connect', onSocketConnect)

    return new Promise((resolve, reject) => {
      resolveRun = resolve
      rejectRun = reject
      syncStatus()
    })
  }

  function reset() {
    detach()
    resolveRun = null
    rejectRun = null
    progress.value = null
  }

  onScopeDispose(detach)

  return { progress, running, track, setSnapshot, reset }
}
