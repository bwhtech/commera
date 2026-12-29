<script setup>
import { Skeleton } from 'frappe-ui'

defineProps({ menu: { type: Boolean, default: false } })
</script>

<template>
  <div class="pb-[3px]" aria-hidden="true">
    <Skeleton class="aspect-video w-full rounded-4 border border-outline-gray-2" />
    <div class="mt-2 flex h-8 items-center justify-between gap-3">
      <Skeleton class="h-4 w-28 rounded-4" />
      <div class="flex gap-3">
        <Skeleton v-if="menu" class="size-8 rounded-4" />
        <Skeleton class="h-8 w-16 rounded-4" />
      </div>
    </div>
    <Skeleton class="mt-1 h-3.5 w-48 max-w-full rounded-4" />
    <Skeleton class="mt-1.5 h-3.5 w-32 rounded-4 max-sm:hidden" />
  </div>
</template>
