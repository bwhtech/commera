<script setup>
import { Checkbox } from 'frappe-ui'
import { __ } from '../../data/translation'

/** Indeterminate / select-all checkbox shown in the card header during split mode. */
defineProps({
  allPicked: { type: Boolean, default: false },
  somePicked: { type: Boolean, default: false },
})

const emit = defineEmits(['toggle-all', 'clear'])
</script>

<template>
  <button
    v-if="somePicked"
    type="button"
    class="flex size-3.5 shrink-0 items-center justify-center rounded-[4px] bg-gray-900 text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
    role="checkbox"
    aria-checked="mixed"
    :aria-label="__('Clear selection')"
    @click="emit('clear')"
  >
    <span class="lucide-minus size-2.5" aria-hidden="true" />
  </button>
  <Checkbox
    v-else
    :model-value="allPicked"
    :aria-label="allPicked ? __('Clear selection') : __('Select all items')"
    @update:model-value="emit('toggle-all')"
  />
</template>
