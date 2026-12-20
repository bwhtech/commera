import { trySubmit, useAdminRead } from './api'
import { getSocket } from '../socket'
import { VARIANT_REALTIME_EVENT, createVariantJobTracker, formatVariantStage } from './variantJobState'

export { VARIANT_REALTIME_EVENT, formatVariantStage }

export function useVariantJob() {
  const statusRequest = useAdminRead('catalog.get_variant_job_status', { immediate: false, quiet: true })
  return createVariantJobTracker({
    getSocket,
    fetchStatus: async (jobId) => {
      const ok = await trySubmit(statusRequest, { job_id: jobId })
      return ok ? statusRequest.data : null
    },
  })
}
