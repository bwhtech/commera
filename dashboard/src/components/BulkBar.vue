<script setup>
import { Button } from 'frappe-ui'

defineProps({
  count: { type: Number, required: true },
  // Whole sentences from the caller, so each translates with its own noun and plural.
  selectedLabel: { type: String, required: true },
  emptyLabel: { type: String, required: true },
  // A bulk action is running: every action, and Done, waits for it rather than racing it.
  busy: { type: Boolean, default: false },
})

const emit = defineEmits(['done'])
</script>

<template>
  <!-- Selection is a mode, not a permanent state: while it is on, a row click picks rather than opens,
       so the bar says so and offers a way out. Fixed at the bottom, so toggling it never moves the rows. -->
  <Transition
    appear
    enter-active-class="transition duration-200 ease-out motion-reduce:transition-none"
    enter-from-class="translate-y-3 opacity-0"
    leave-active-class="transition duration-150 ease-in motion-reduce:transition-none"
    leave-to-class="translate-y-3 opacity-0"
  >
    <div
      class="fixed inset-x-0 bottom-[calc(1.25rem+var(--toast-offset-bottom,0px))] z-30 mx-auto w-max max-w-[calc(100vw-1.5rem)] rounded-5 border border-outline-gray-2 bg-surface-base px-3 py-2 shadow-2xl"
    >
      <div class="flex flex-wrap items-center gap-x-3 gap-y-2">
        <div class="flex min-w-0 items-center gap-2" aria-live="polite">
          <span
            v-if="count"
            class="inline-flex h-6 min-w-6 shrink-0 items-center justify-center gap-1 rounded-full bg-surface-gray-7 px-2 text-sm font-medium text-ink-white tabular-nums"
            aria-hidden="true"
          >
            <span class="lucide-check size-3.5" />
            {{ count }}
          </span>
          <div class="min-w-0">
            <p class="truncate text-base text-ink-gray-8">{{ count ? selectedLabel : emptyLabel }}</p>
            <p v-if="!count" class="text-sm text-ink-gray-5 max-sm:hidden">
              {{ __('Rows pick instead of opening while this is on.') }}
            </p>
          </div>
        </div>
        <div class="ms-auto flex flex-wrap items-center gap-2">
          <!-- A fieldset so every action a screen slots in is inert with nothing selected, whatever it
               is: each handler already returns early on an empty selection, which read as a dead click. -->
          <fieldset v-if="$slots.default" :disabled="!count || busy" class="flex flex-wrap gap-2 disabled:opacity-50">
            <slot :count="count" />
          </fieldset>
          <Button :label="__('Done')" icon-left="lucide-check" variant="solid" theme="gray" :disabled="busy" @click="emit('done')" />
        </div>
      </div>
    </div>
  </Transition>
</template>
