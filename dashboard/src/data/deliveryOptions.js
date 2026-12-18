import { computed, ref } from 'vue'
import { createAdminCaller } from './adminCaller'
import { wasAborted } from './api'
import { money } from './format'
import { __ } from './translation'
import { singleFlight } from '../utils/sequence'


const options = ref([])
const ruleRows = ref([])
const providers = ref([])
const offlineProvider = ref('')
const country = ref('')
const currency = ref('')

// A refused read leaves `options` empty, which reads as "this store has no delivery
// options" unless the failure is kept.
const loadError = ref(null)
const loaded = ref(false)

const { attempt, call, loading } = createAdminCaller('delivery_options.')

const rowCounts = computed(() => {
  const counts = {}
  for (const row of ruleRows.value) counts[row.shipping_service] = (counts[row.shipping_service] ?? 0) + 1
  return counts
})

function apply(data) {
  if (!data) return

  options.value = data.options ?? []
  ruleRows.value = data.rule_rows ?? []
  providers.value = data.providers ?? []
  offlineProvider.value = data.offline_provider ?? ''
  country.value = data.country ?? ''
  currency.value = data.currency ?? ''
}

async function load() {
  const { data, error } = await attempt('get_delivery_options')
  // A newer read of the same endpoint aborted this one, and its answer settles the state.
  if (wasAborted(error)) return
  loadError.value = error
  apply(data)
  // Only an answer counts as loaded: after a refusal the next open reads again.
  if (data) loaded.value = true
}

const loadOnce = singleFlight(async () => {
  if (!loaded.value) await load()
})

// Run a mutation and adopt the screen it returns, or null when the server refused it.
async function mutate(method, params = {}) {
  const data = await call(method, params)
  if (!data) return null

  apply(data)
  return data
}

export function useDeliveryOptions() {
  return {
    options,
    ruleRows,
    rowCounts,
    providers,
    offlineProvider,
    country,
    currency,
    loadError,
    loaded,
    loading,
    load,
    loadOnce,
    mutate,
  }
}

export function chargeLabel(row) {
  return row.free_shipping || !Number(row.shipping_amount) ? __('Free') : money(row.shipping_amount)
}
