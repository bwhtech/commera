<script setup>
import { Skeleton } from 'frappe-ui'

// Shaped like PluginRow, so nothing moves when the plugins arrive.
const TITLE_WIDTHS = ['w-28', 'w-36', 'w-24']
</script>

<template>
  <div class="mt-2 divide-y divide-outline-gray-1 border-y border-outline-gray-1" aria-hidden="true">
    <div v-for="width in TITLE_WIDTHS" :key="width" class="flex items-center gap-3 px-2 py-3">
      <Skeleton class="size-8 shrink-0 rounded-4" />
      <div class="min-w-0 flex-1">
        <Skeleton class="h-4 rounded-4" :class="width" />
        <Skeleton class="mt-1 h-3.5 w-40 max-w-full rounded-4" />
      </div>
      <Skeleton class="me-7 h-5 w-12 shrink-0 rounded-full" />
    </div>
  </div>
</template>
