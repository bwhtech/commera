<script setup>
import { Button } from 'frappe-ui'

/** Default card footer: optional left-side split trigger and right-side primary/secondary actions. */
defineProps({
  canSplit: { type: Boolean, default: false },
  splitLabel: { type: String, default: '' },
  buttonSize: { type: String, default: 'sm' },
  busy: { type: Boolean, default: false },
})

const emit = defineEmits(['split'])
</script>

<template>
  <div class="min-w-0 flex-1">
    <Button
      v-if="canSplit"
      class="w-full max-sm:!text-base sm:-ms-2 sm:w-auto"
      variant="ghost"
      :size="buttonSize"
      icon-left="lucide-split"
      :label="splitLabel"
      :disabled="busy"
      @click="emit('split')"
    />
  </div>
  <div class="flex flex-col-reverse gap-2 sm:shrink-0 sm:flex-row">
    <slot />
  </div>
</template>
