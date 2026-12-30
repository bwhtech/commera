<script setup>
import { ref, watch } from 'vue'
import { Button } from 'frappe-ui'
import { prefersReducedMotion } from '../../../utils/reveal'

const props = defineProps({
  isShown: { type: Boolean, default: false },
})

// A change made from the keyboard shows its result at once.
const isAnimated = ref(true)
watch(
  () => props.isShown,
  () => (isAnimated.value = !prefersReducedMotion() && !document.querySelector(':focus-visible')),
)

function reloadPage() {
  window.location.reload()
}
</script>

<template>
  <!-- Always mounted: a screen reader announces only what appears inside a status it already knows. -->
  <div class="shrink-0" :class="{ 'sidebar-reload-bar': isShown }" role="status">
    <Transition
      :css="isAnimated"
      enter-active-class="transition-[opacity,transform] duration-200 ease-out-strong"
      enter-from-class="translate-y-2 opacity-0"
      leave-active-class="transition-opacity duration-150 ease-out-strong"
      leave-to-class="opacity-0"
    >
      <div
        v-if="isShown"
        class="flex items-center justify-between gap-4 border-t border-outline-gray-1 bg-surface-gray-1 px-4 py-2.5 sm:px-[4.4rem]"
      >
        <p class="text-p-base text-ink-gray-7">{{ __('Reload to update the sidebar.') }}</p>
        <Button class="shrink-0" variant="outline" icon-left="lucide-rotate-cw" :label="__('Reload page')" @click="reloadPage" />
      </div>
    </Transition>
  </div>
</template>
