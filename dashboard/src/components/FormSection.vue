<script setup>
defineProps({
  title: { type: String, default: '' },
  hint: { type: String, default: '' },
})
</script>

<!-- Shared card frame for record detail sections. Fixed header min-height and items-center keep
     neighboring cards aligned whether or not their header carries action buttons. -->
<template>
  <section class="scroll-mt-4 rounded-5 border border-outline-gray-1">
    <div
      v-if="title || $slots.actions"
      class="flex min-h-12 flex-wrap items-center justify-between gap-2 px-4 py-2.5"
    >
      <div v-if="title" class="min-w-0">
        <h2 class="text-lg-semibold text-ink-gray-8">{{ title }}</h2>
        <p v-if="hint" class="mt-0.5 text-p-sm text-ink-gray-6">{{ hint }}</p>
      </div>
      <div v-if="$slots.actions" class="flex shrink-0 items-center gap-1.5">
        <slot name="actions" />
      </div>
    </div>
    <div v-if="$slots.default" class="px-4 py-4" :class="{ 'border-t border-outline-gray-1': title || $slots.actions }">
      <slot />
    </div>
  </section>
</template>
