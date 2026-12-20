import { computed, onScopeDispose } from 'vue'
import { toast } from 'frappe-ui'
import { router } from '../router'
import { productRoute } from '../ia/routes'
import { getSocket } from '../socket'
import { trySubmit, useAdminAction, useAdminRead } from './api'
import {
  VARIANT_REALTIME_EVENT,
  createVariantJobCoordinator,
  formatVariantStage,
  serializeAsync,
} from './variantJobState'

export { VARIANT_REALTIME_EVENT, formatVariantStage }

const statusRequest = useAdminRead('catalog.get_variant_job_status', { immediate: false, quiet: true })
const retryRequest = useAdminAction('catalog.retry_variant_job')

function isMissingJobError(error) {
  return error?.type === 'DoesNotExistError' || /^\s*DoesNotExistError\b/.test(error?.message ?? '')
}

const fetchStatus = serializeAsync(async (jobId) => {
  try {
    return (await statusRequest.submit({ job_id: jobId })) ?? null
  } catch (error) {
    return isMissingJobError(error) ? { missing: true } : null
  }
})

const retryJob = serializeAsync(async (jobId) => {
  const ok = await trySubmit(retryRequest, { job_id: jobId })
  return ok ? retryRequest.data : null
})

const coordinator = createVariantJobCoordinator({
  getSocket,
  fetchStatus,
  retryJob,
  toast,
  isViewingProduct: (itemTemplate) =>
    router.currentRoute.value?.name === 'ProductDetail' && router.currentRoute.value?.params?.id === itemTemplate,
  openProduct: (itemTemplate) => router.push(productRoute(itemTemplate)),
})

export const captureVariantJobSeq = () => coordinator.captureSnapshotSeq()
export const startVariantJob = (jobMeta, options) => coordinator.start(jobMeta, options)
export const syncProductVariantJob = (itemTemplate, serverJob, options) =>
  coordinator.syncFromProduct(itemTemplate, serverJob, options)

export function useProductVariantJob(getItemTemplate, { onSettled } = {}) {
  const progress = computed(() => {
    const id = getItemTemplate()
    return id ? (coordinator.jobs[id] ?? null) : null
  })
  const running = computed(() => progress.value?.status === 'queued' || progress.value?.status === 'running')
  const retrying = computed(() => {
    const id = getItemTemplate()
    return id ? Boolean(coordinator.retrying[id]) : false
  })

  if (onSettled) {
    const stop = coordinator.onSettled((itemTemplate, payload) => {
      if (itemTemplate === getItemTemplate()) onSettled(payload)
    })
    onScopeDispose(stop)
  }

  return {
    progress,
    running,
    retrying,
    retry: () => {
      const id = getItemTemplate()
      return id ? coordinator.retry(id, coordinator.jobs[id]?.job_id) : null
    },
  }
}
