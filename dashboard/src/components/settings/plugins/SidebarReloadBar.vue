<script setup>
import { Button } from 'frappe-ui'

defineProps({
  isShown: { type: Boolean, default: false },
})

function reloadPage() {
  window.location.reload()
}
</script>

<template>
  <!-- Always mounted: a screen reader announces only what appears inside a status it already knows. -->
  <div class="shrink-0" role="status">
    <div
      v-if="isShown"
      class="flex items-center justify-between gap-4 border-t border-outline-gray-1 bg-surface-gray-1 px-4 py-2.5 sm:px-[4.4rem]"
    >
      <p class="text-p-sm text-ink-gray-7">{{ __('The sidebar shows your changes on the next page load.') }}</p>
      <Button class="shrink-0" variant="outline" icon-left="lucide-rotate-cw" :label="__('Reload')" @click="reloadPage" />
    </div>
  </div>
</template>
