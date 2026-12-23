<script setup>
import { Button } from 'frappe-ui'

function reloadPage() {
  window.location.reload()
}
</script>

<template>
  <!-- Under the scrolling body, so a switch never moves from under the pointer when the bar appears. -->
  <div
    class="flex shrink-0 items-center justify-between gap-4 border-t border-outline-gray-1 bg-surface-gray-1 px-4 py-2.5 sm:px-[4.4rem]"
    role="status"
  >
    <p class="text-p-sm text-ink-gray-7">{{ __('The sidebar shows your changes on the next page load.') }}</p>
    <Button class="shrink-0" variant="outline" icon-left="lucide-rotate-cw" :label="__('Reload')" @click="reloadPage" />
  </div>
</template>
