<script setup>
import Reveal from './Reveal.vue'

// One optional rule: closed it says what is set, open it holds the controls.
defineProps({
  title: { type: String, required: true },
  summary: { type: String, default: '' },
})
const open = defineModel('open', { type: Boolean, default: false })
</script>

<template>
  <section>
    <button
      type="button"
      class="flex min-h-14 w-full items-center gap-3 px-4 py-2.5 text-start focus-visible:-outline-offset-2 can-hover:hover:bg-surface-gray-1"
      :aria-expanded="open"
      @click="open = !open"
    >
      <span class="min-w-0 flex-1 sm:flex sm:items-baseline sm:gap-3">
        <span class="block shrink-0 text-base-medium text-ink-gray-8 sm:w-44">{{ title }}</span>
        <span class="block min-w-0 text-p-sm text-ink-gray-6 max-sm:line-clamp-2 sm:flex-1 sm:truncate">{{ summary }}</span>
      </span>
      <span
        class="lucide-chevron-down size-4 shrink-0 text-ink-gray-5 transition-transform duration-200 ease-out-strong motion-reduce:transition-none"
        :class="{ 'rotate-180': open }"
        aria-hidden="true"
      />
    </button>
    <Reveal :open="open">
      <div class="-mt-1 space-y-4 px-4 pb-4"><slot /></div>
    </Reveal>
  </section>
</template>
