import { computed, ref } from 'vue'
import { createAdminCaller } from './adminCaller'
import { wasAborted } from './api'
import { money } from './format'
import { __ } from './translation'
import { singleFlight } from '../utils/sequence'

/**
 * The delivery options a shopper picks between at checkout.
 *
 * A sibling of the carrier registry, not a copy of it: a carrier is a connection with
 * keys, a delivery option is a line on the checkout page with a price. The server owns
 * every rule about both — which is why each mutation here answers with the whole screen
 * and this store adopts it, the way theme.js does, rather than patching a row by hand.
 */

const options = ref([])
// The enabled carriers a Live option can ask for a quote; none means Live cannot be picked.
const providers = ref([])
const currency = ref('')

// A refused read leaves `options` empty, which reads as "this store has no delivery
// options" unless the failure is kept.
const loadError = ref(null)
const loaded = ref(false)

const { attempt, call, loading } = createAdminCaller('delivery_options.')

const enabledCount = computed(() => options.value.filter((option) => option.enabled).length)

function apply(data) {
  if (!data) return

  options.value = data.options ?? []
  providers.value = data.providers ?? []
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

// Loads once per dialog open rather than on every tab switch, and callers that ask while it
// reads share the one read. Every mutation re-reads anyway, because the answer to one is the
// refreshed screen.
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
    providers,
    currency,
    enabledCount,
    loadError,
    loaded,
    loading,
    load,
    loadOnce,
    mutate,
  }
}

const COURIER_CHOICE_LABELS = {
  Cheapest: () => __('cheapest'),
  Fastest: () => __('fastest'),
}

const byFromValue = (first, second) => Number(first.from_value) - Number(second.from_value)

export function stepPrice(step) {
  return step.free_shipping || !Number(step.shipping_amount) ? __('Free') : money(step.shipping_amount)
}

function describeSteps(steps) {
  return [...steps].sort(byFromValue).map((step, index) => {
    const from = Number(step.from_value) || 0
    if (index === 0 && !from) return stepPrice(step)
    const price = step.free_shipping || !Number(step.shipping_amount) ? __('free') : money(step.shipping_amount)
    return __('{0} from {1}', [price, money(from)])
  })
}

function describeLive(option) {
  const courier = COURIER_CHOICE_LABELS[option.courier_choice]?.() ?? option.service_code
  const parts = [[option.provider, courier].filter(Boolean).join(' ')]
  if (Number(option.markup_percent)) parts[0] += ` + ${Number(option.markup_percent)}%`
  if (Number(option.handling_fee)) parts.push(__('+{0} handling', [money(option.handling_fee)]))
  if (Number(option.backup_charge)) parts.push(__('{0} if no live price', [money(option.backup_charge)]))
  return parts
}

// One line for the option's row, in the order checkout reads the price: its steps, or the provider's quote.
export function priceSummary(option) {
  const parts = option.price_type === 'Live' ? describeLive(option) : describeSteps(option.price_steps ?? [])
  return parts.join(' · ')
}

// Checkout offers an option only when something can price it: a step, a provider quote or the backup charge.
export function isPriced(option) {
  return Boolean(option.price_steps?.length || option.provider || Number(option.backup_charge))
}
