<script setup>
import { computed } from 'vue'
import { FormControl } from 'frappe-ui'

// A stored 0 means "not set" on these fields, so it shows as empty with the placeholder saying what that means.
const model = defineModel({ type: [Number, String], default: 0 })
defineProps({ prefix: { type: String, default: '' }, suffix: { type: String, default: '' }, whole: { type: Boolean, default: false } })

const shown = computed(() => (model.value === 0 || model.value == null ? '' : model.value))

function update(typed) {
  if (typed === '') model.value = 0
  // "0", "0." and "1.50" are still being typed; a finished number is stored as one, so undoing an edit undoes it.
  else model.value = Number(typed) && String(Number(typed)) === typed ? Number(typed) : typed
}
</script>

<template>
  <FormControl :model-value="shown" type="number" min="0" :step="whole ? 1 : 'any'" :inputmode="whole ? 'numeric' : 'decimal'" @update:model-value="update">
    <template v-if="prefix" #prefix><span class="text-sm text-ink-gray-6">{{ prefix }}</span></template>
    <template v-if="suffix" #suffix><span class="text-sm text-ink-gray-6">{{ suffix }}</span></template>
  </FormControl>
</template>
