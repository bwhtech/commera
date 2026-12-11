import { computed, ref } from 'vue'
import { createAdminCaller } from './adminCaller'
import { wasAborted } from './api'
import { money } from './format'
import { __ } from './translation'
import { singleFlight } from '../utils/sequence'

// Every mutation answers with the whole screen and this store adopts it, rather than
// patching a row by hand: the server owns the rule rows' boundaries.

const options = ref([])
// The store rule's rows, each pricing one option from an order total up.
const ruleRows = ref([])
// The enabled provider profiles a service can belong to.
const providers = ref([])
// The provider with no carrier API: its services are priced only by rule rows.
const offlineProvider = ref('')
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

// Loads once per dialog open; callers that ask while it reads share the one read.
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
