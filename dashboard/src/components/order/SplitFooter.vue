<script setup>
import { Button } from 'frappe-ui'
import { __ } from '../../data/translation'
import { unitsLabel } from './fulfilmentView'

/** Selection summary, Clear, Cancel, and caller-provided action buttons during split mode. */
defineProps({
  picked: { type: Number, required: true },
  totalUnits: { type: Number, required: true },
  emptyTitle: { type: String, required: true },
  hint: { type: String, required: true },
  buttonSize: { type: String, default: 'sm' },
  busy: { type: Boolean, default: false },
})

const emit = defineEmits(['clear', 'cancel'])
</script>

<template>
  <div class="min-w-0 flex-1">
    <p v-if="picked" class="flex items-baseline justify-between gap-2 text-base text-ink-gray-8 sm:justify-start">
      <span>
        <span class="tabular-nums">{{ picked }}</span> {{ __('of {0} selected', [unitsLabel(totalUnits)]) }}
      </span>
      <button
        type="button"
        class="-m-2 rounded p-2 text-sm text-ink-gray-6 underline decoration-outline-gray-3 underline-offset-2 hover:text-ink-gray-9 hover:decoration-current focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 sm:m-0 sm:p-0"
        @click="emit('clear')"
      >
        {{ __('Clear') }}
      </button>
    </p>
    <p v-else class="text-base font-medium text-ink-gray-8">{{ emptyTitle }}</p>
    <p class="text-sm text-ink-gray-6">{{ hint }}</p>
  </div>
  <div class="flex flex-col-reverse gap-2 sm:shrink-0 sm:flex-row">
    <Button
      class="w-full max-sm:!text-base sm:w-auto"
      variant="ghost"
      :size="buttonSize"
      :label="__('Cancel')"
      :disabled="busy"
      @click="emit('cancel')"
    />
    <slot />
  </div>
</template>
