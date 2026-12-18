<script setup>
import { ref, watch } from 'vue'
import { Button, FormControl } from 'frappe-ui'
import { useAdminAction } from '../../data/api'
import { moneyIn } from '../../data/formatter'
import { errorMessage } from '../../data/errors'
import { __ } from '../../data/translation'

const props = defineProps({ country: String, currency: String })
const destination = ref(props.country)
const subtotal = ref('')
const weight = ref('1')
const result = ref(null)
const error = ref('')
const quote = useAdminAction('delivery_options.preview_delivery', { quiet: true })
let request = 0

watch([destination, subtotal, weight], () => {
  request++
  result.value = null
  error.value = ''
})

async function check() {
  const id = ++request
  error.value = ''
  result.value = null
  try {
    const rows = await quote.submit({ country: destination.value, subtotal: Number(subtotal.value), weight: Number(weight.value) })
    if (request === id) result.value = rows
  } catch (reason) {
    if (request === id) error.value = errorMessage(reason)
  }
}
</script>

<template>
  <details class="mb-4 rounded-4 border border-outline-gray-2 px-3 py-2">
    <summary class="cursor-pointer text-base font-medium text-ink-gray-8">{{ __('Test delivery rate') }}</summary>
    <p class="mt-2 text-p-sm text-ink-gray-6">
      {{ __('Saved local rates by country. Excludes carrier quotes, discounts and tax.') }}
    </p>
    <form class="mt-3 flex flex-wrap items-end gap-2" @submit.prevent="check">
      <FormControl v-model="destination" class="min-w-28 flex-1" :label="__('Country')" required />
      <FormControl v-model="subtotal" class="min-w-28 flex-1" type="number" step="any" min="0" :label="__('Subtotal ({0})', [currency])" required />
      <FormControl v-model="weight" class="w-24" type="number" step="any" min="0" :label="__('Weight (kg)')" required />
      <Button type="submit" variant="solid" :loading="quote.loading" :disabled="!destination || subtotal === '' || !weight && weight !== 0" :label="__('Check rate')" />
    </form>
    <div role="status" class="text-p-sm">
      <p v-if="error" class="mt-2 text-ink-red-4">{{ error }}</p>
      <p v-else-if="result?.length === 0" class="mt-2">{{ __('No local rate covers this cart.') }}</p>
      <div v-for="row in result" :key="row.title" class="mt-3 flex flex-wrap justify-between gap-1 tabular-nums">
        <span>{{ row.title }} · {{ moneyIn(row.amount, currency) }} {{ row.description }}</span>
        <strong>{{ __('With delivery {0}', [moneyIn(Number(subtotal) + row.amount, currency)]) }}</strong>
      </div>
    </div>
  </details>
</template>
