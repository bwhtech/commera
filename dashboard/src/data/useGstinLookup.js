import { ref, watch } from 'vue'
import { emptyGstAddress, isGstin, normalizeGstin, prefillGstAddress } from '../ia/gstAddress'
import { createAdminCaller } from './adminCaller'

const { attempt } = createAdminCaller('taxes.')

export function useGstinLookup(gstin, address) {
  const profile = ref(null)
  const isLookingUp = ref(false)
  let prefilled = emptyGstAddress()

  watch(
    () => normalizeGstin(gstin()),
    async (value) => {
      profile.value = null
      isLookingUp.value = isGstin(value)
      if (!isLookingUp.value) return
      const { data } = await attempt('look_up_store_gstin', { gstin: value }, { quiet: true })
      if (normalizeGstin(gstin()) !== value) return
      isLookingUp.value = false
      if (data?.gstin !== value) return
      profile.value = data
      prefillGstAddress(address, prefilled, data.address)
      prefilled = data.address
    },
    { immediate: true },
  )

  return { profile, isLookingUp }
}
